"""LangGraph 构图与任务执行器（§4.2 / §4.3 / §8）。

- 五个节点串行编排，checkpoint 落 SQLite（thread_id = task_id，重启可续跑）；
- 节点 Hooks 负责「写穿镜像：task_mirror + Redis 进度」（§6.3 时序）；
- HITL：validate_input 内 interrupt() 挂起 → resume(Command(resume=...)) 恢复；
- 收尾：任务成功/降级 → 沉淀长期记忆（§6.3 职责二）与结果登记（§5.5）。
"""
from __future__ import annotations

import logging
import sqlite3
import threading
from pathlib import Path
from typing import Any, Optional

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.errors import GraphInterrupt
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, RunnableConfig

from ..config import settings
from ..memory.redis_memory import RedisMemory
from ..memory.sqlite_store import SqliteStore
from .nodes import (
    merge_audio_video,
    script_generation,
    split_ppt,
    validate_input,
    video_generation,
)
from .state import (
    NODE_ORDER,
    NodeName,
    PPT2VideoState,
    TaskStatus,
)

log = logging.getLogger("ppt2video.builder")

MAX_PROGRESS = 1.0


class TaskCancelled(Exception):
    """用户取消任务（§4.4 CANCELLED）。"""


class TaskRunner:
    """图执行器：构图、执行、恢复、取消；负责状态镜像与长期记忆沉淀。"""

    def __init__(self, store: SqliteStore, memory: RedisMemory,
                 checkpointer_path: Optional[str] = None):
        self.store = store
        self.memory = memory
        self._checkpointer_path = checkpointer_path or settings.sqlite_path
        # 自有 checkpoint 连接：与 runner 生命周期一致（新版 from_conn_string 为
        # 上下文管理器，直接使用会在 with 退出后关闭连接、图无法续跑）
        Path(self._checkpointer_path).parent.mkdir(parents=True, exist_ok=True)
        self._ckpt_conn = sqlite3.connect(self._checkpointer_path, check_same_thread=False)
        self.graph = self._build_graph()
        self._run_lock = threading.Lock()

    def close(self) -> None:
        try:
            self._ckpt_conn.close()
        except sqlite3.Error:
            pass

    # ---------- 构图（§4.2） ----------
    def _build_graph(self):
        builder = StateGraph(PPT2VideoState)
        builder.add_node(NodeName.VALIDATE, self._wrapped(validate_input, NodeName.VALIDATE))
        builder.add_node(NodeName.SPLIT, self._wrapped(split_ppt, NodeName.SPLIT))
        builder.add_node(NodeName.SCRIPT, self._wrapped(script_generation, NodeName.SCRIPT))
        builder.add_node(NodeName.VIDEO, self._wrapped(video_generation, NodeName.VIDEO))
        builder.add_node(NodeName.MERGE, self._wrapped(merge_audio_video, NodeName.MERGE))

        builder.add_edge(START, NodeName.VALIDATE)
        # HITL 挂起/恢复都在 validate_input 节点内部完成，无需条件边（§4.2）
        builder.add_edge(NodeName.VALIDATE, NodeName.SPLIT)
        builder.add_edge(NodeName.SPLIT, NodeName.SCRIPT)
        builder.add_edge(NodeName.SCRIPT, NodeName.VIDEO)
        builder.add_edge(NodeName.VIDEO, NodeName.MERGE)
        builder.add_edge(NodeName.MERGE, END)

        checkpointer = SqliteSaver(self._ckpt_conn)
        return builder.compile(checkpointer=checkpointer)

    def _config(self, task_id: str) -> dict:
        return {"configurable": {"thread_id": task_id}}

    # ---------- 节点 Hooks：写穿镜像 + 进度（§6.3 时序） ----------
    def _wrapped(self, node_fn, node_name: str):
        def wrapper(state: dict, config: RunnableConfig):
            task_id = state.get("task_id", "?")
            if self._is_cancelled(task_id):
                raise TaskCancelled(f"任务 {task_id} 已被用户取消")
            # 进入节点：RUNNING + 进度
            self.store.update_task_status(
                task_id, TaskStatus.RUNNING, current_node=node_name,
                progress=self._stage_progress(node_name), state=state,
            )
            self.memory.update_progress(task_id, self._stage_progress(node_name), node_name, "enter")
            try:
                update = node_fn(state)
            except GraphInterrupt:
                # HITL 挂起：中断标记需等 langgraph 写入 checkpoint 后才能读取，
                # 挂起镜像的同步统一放在 execute/resume 收尾处（_mirror_interrupt）
                raise
            except Exception as exc:
                log.exception("[%s] 节点 %s 执行异常", task_id, node_name)
                raise
            # 节点正常退出：以 checkpoint 为准同步镜像（RUNNING 进度推进）
            self._sync_mirror(config, task_id, node_name)
            return update

        return wrapper

    def _mirror_interrupt(self, config: RunnableConfig, task_id: str) -> None:
        """HITL 挂起收尾：从 checkpoint 读取 pending interrupt，镜像置 WAITING_INPUT（§4.3）。"""
        snapshot = self.graph.get_state(config)
        values = dict(snapshot.values)
        next_nodes = tuple(snapshot.next or ())
        node_name = next_nodes[0] if next_nodes else NodeName.VALIDATE
        interrupts = list(getattr(snapshot, "interrupts", None) or [])
        missing = values.get("missing") or []
        for it in interrupts:
            val = getattr(it, "value", None)
            if isinstance(val, dict) and val.get("missing"):
                missing = val["missing"]
                break
        self.store.update_task_status(
            task_id, TaskStatus.WAITING_INPUT, current_node=node_name,
            missing=missing, state=values,
        )
        self.memory.save_task_state(task_id, values)
        self.memory.update_progress(task_id, self._stage_progress(node_name),
                                    node_name, "waiting_input")

    def _sync_mirror(self, config: RunnableConfig, task_id: str, node_name: str) -> None:
        """从 checkpoint 同步任务镜像：区分 RUNNING 与 WAITING_INPUT（§4.3）。"""
        snapshot = self.graph.get_state(config)
        values = dict(snapshot.values)
        interrupts = list(getattr(snapshot, "interrupts", None) or [])
        if interrupts:
            missing = values.get("missing") or []
            for it in interrupts:
                val = getattr(it, "value", None)
                if isinstance(val, dict) and val.get("missing"):
                    missing = val["missing"]
                    break
            self.store.update_task_status(
                task_id, TaskStatus.WAITING_INPUT, current_node=node_name,
                missing=missing, state=values,
            )
            self.memory.save_task_state(task_id, values)
            self.memory.update_progress(task_id, self._stage_progress(node_name),
                                        node_name, "waiting_input")
        else:
            self.store.update_task_status(
                task_id, TaskStatus.RUNNING, current_node=node_name,
                progress=self._stage_progress(node_name), state=values,
            )
            self.memory.save_task_state(task_id, values)
            self.memory.update_progress(task_id, self._stage_progress(node_name),
                                        node_name, "exit")

    @staticmethod
    def _stage_progress(node_name: str) -> float:
        from .state import NODE_PROGRESS

        return NODE_PROGRESS.get(node_name, 0.0)

    # ---------- 执行 / 恢复 ----------
    def _is_cancelled(self, task_id: str) -> bool:
        mirror = self.store.get_task_mirror(task_id)
        return bool(mirror and mirror.get("status") == TaskStatus.CANCELLED)

    def _ensure_mirror(self, initial: dict) -> None:
        """保证镜像行存在（API 层已建；直接以图方式执行时兜底建行）。已有行不覆盖。"""
        task_id = initial["task_id"]
        if not self.store.get_task_mirror(task_id):
            self.store.upsert_task_mirror(
                task_id,
                initial.get("session_id") or "session-anon",
                TaskStatus.PENDING,
                current_node=NodeName.VALIDATE,
                progress=0.0,
                state=initial,
            )

    def _fail_task(self, task_id: str, exc: Exception) -> None:
        """节点异常收尾：FAILED + 错误写入 State 镜像（§4.4 / §10）。"""
        mirror = self.store.get_task_mirror(task_id) or {}
        state = dict(mirror.get("state_json") or {})
        state["error"] = str(exc)
        self.store.update_task_status(
            task_id, TaskStatus.FAILED, current_node="", progress=MAX_PROGRESS,
            missing=[], state=state,
        )
        self.memory.update_progress(task_id, MAX_PROGRESS, "failed", str(exc))

    def execute(self, initial: dict) -> dict:
        """全量执行（同步）。normal 完成返回 {completed: True, state}；HITL 挂起返回 {completed: False, state}。"""
        task_id = initial["task_id"]
        self._ensure_mirror(initial)
        with self._run_lock:
            config = self._config(task_id)
            try:
                result = self.graph.invoke(initial, config)
                if "__interrupt__" in (result or {}):
                    # 新版 langgraph：中断时 invoke 正常返回 __interrupt__ 键（兼容旧版异常路径）
                    self._mirror_interrupt(config, task_id)
                    snapshot = self.graph.get_state(config)
                    return {"completed": False, "state": dict(snapshot.values)}
                final = self.graph.get_state(config).values
                self._finalize(task_id, dict(final))
                return {"completed": True, "state": dict(final)}
            except GraphInterrupt:
                self._mirror_interrupt(config, task_id)
                snapshot = self.graph.get_state(config)
                return {"completed": False, "state": dict(snapshot.values)}

    def start(self, initial: dict) -> None:
        """后台线程执行（API 调度入口）。"""
        def _run():
            try:
                self.execute(initial)
            except TaskCancelled:
                pass  # 状态已置 CANCELLED
            except Exception as exc:
                task_id = initial.get("task_id", "?")
                log.exception("[%s] 图执行未恢复错误 → FAILED", task_id)
                self.store.update_task_status(task_id, TaskStatus.FAILED,
                                              current_node="", error=str(exc))
                self.memory.update_progress(task_id, MAX_PROGRESS, "failed", str(exc))

        threading.Thread(target=_run, name=f"task-{initial.get('task_id', '?')}", daemon=True).start()

    def start_resume(self, task_id: str, fix_data: dict) -> None:
        """HITL 恢复的后台执行入口（§9.2：POST resume 立即返回，SSE 继续推送进度）。

        resume 内部会跑完后续拆图/讲稿/视频/合片节点，耗时可能远超 HTTP 超时，
        因此不能同步阻塞请求；异常统一落 FAILED（§4.4）。
        """
        def _run():
            try:
                self.resume(task_id, fix_data)
            except TaskCancelled:
                pass  # 状态已置 CANCELLED
            except Exception as exc:
                log.exception("[%s] resume 执行失败 → FAILED", task_id)
                self._fail_task(task_id, exc)

        self.store.update_task_status(
            task_id, TaskStatus.RUNNING, current_node=NodeName.VALIDATE,
            progress=self._stage_progress(NodeName.VALIDATE), missing=[],
        )
        threading.Thread(target=_run, name=f"resume-{task_id}", daemon=True).start()

    def resume(self, task_id: str, fix_data: dict) -> dict:
        """HITL 恢复：Command(resume=补齐数据)（§4.2/§4.3）。"""
        with self._run_lock:
            config = self._config(task_id)
            snapshot_before = self.graph.get_state(config)
            if snapshot_before.next == ():
                raise RuntimeError(f"任务 {task_id} 未处于挂起状态")
            try:
                result = self.graph.invoke(Command(resume=fix_data), config)
                if "__interrupt__" in (result or {}):
                    # 补齐后仍缺要素 → 再次挂起（可多轮，§10）
                    self._mirror_interrupt(config, task_id)
                    snapshot = self.graph.get_state(config)
                    return {"completed": False, "state": dict(snapshot.values)}
                final = self.graph.get_state(config).values
                self._finalize(task_id, dict(final))
                return {"completed": True, "state": dict(final)}
            except GraphInterrupt:
                self._mirror_interrupt(config, task_id)
                snapshot = self.graph.get_state(config)
                return {"completed": False, "state": dict(snapshot.values)}
            except Exception as exc:
                # 节点不可恢复错误：立即落 FAILED，避免任务永久卡在 RUNNING（§10）
                self._fail_task(task_id, exc)
                raise

    # ---------- 取消 / 过期 ----------
    def cancel(self, task_id: str, session_id: Optional[str] = None) -> None:
        """取消任务（§8.1 POST /cancel）：标记 CANCELLED + 清理产物与 Redis key（§10）。"""
        if not self.store.get_task_mirror(task_id):
            self.store.upsert_task_mirror(
                task_id, session_id or "session-anon", TaskStatus.CANCELLED,
                current_node=None, progress=0.0,
            )
        self.store.update_task_status(task_id, TaskStatus.CANCELLED)
        self.memory.clear_task(task_id)
        artifact = settings.artifact_root / task_id
        if artifact.exists():
            import shutil

            shutil.rmtree(artifact, ignore_errors=True)

    def cleanup_hitl_expired(self, hours: Optional[int] = None) -> int:
        """清理 HITL 挂起超时任务（§4.3：24h 过期 → EXPIRED）。"""
        return self.store.expire_waiting_inputs(hours or settings.hitl_expire_hours)

    # ---------- 收尾：长期记忆沉淀（§6.3 职责二 / §5.5 结果登记） ----------
    def _finalize(self, task_id: str, final: dict) -> None:
        status = TaskStatus.DEGRADED if final.get("degraded") else TaskStatus.SUCCEEDED
        final_video = final.get("final_video") or ""
        self.store.update_task_status(
            task_id, status, current_node=NodeName.MERGE, progress=1.0, state=final,
        )
        self.memory.save_task_state(task_id, final)
        self.memory.update_progress(task_id, MAX_PROGRESS, "done",
                                    "completed" if status == TaskStatus.SUCCEEDED else "degraded")
        # 长期记忆沉淀（§7）
        user_id = final.get("user_id") or "anonymous"
        session_id = final.get("session_id") or "session-anon"
        self.memory.push_recent(session_id, task_id)

        tts_choice = final.get("tts_choice") or ""
        if tts_choice:
            try:
                from ..providers import get_registry

                provider, voice = get_registry().resolve_voice(tts_choice)
                self.store.set_user_preference(user_id, "last_tts_choice", tts_choice)
                self.store.record_tts_usage(user_id, provider, voice)
            except Exception:  # noqa: BLE001 - 偏好沉淀失败不影响任务
                log.warning("[%s] TTS 偏好沉淀失败", task_id)

        ppt_name = ""
        ppt_path = final.get("ppt_path")
        if ppt_path:
            from pathlib import Path

            ppt_name = Path(ppt_path).name
        self.store.add_task_history(
            {
                "task_id": task_id,
                "user_id": user_id,
                "ppt_name": ppt_name,
                "tts_choice": tts_choice,
                "page_count": len(final.get("page_images") or []),
                "video_url": f"/api/tasks/{task_id}/video" if final_video else "",
                "cost_estimate": len(final.get("page_images") or []) * 0.5,  # 占位估算
                "status": status,
                "degraded": final.get("degraded", False),
                "error": None,
            }
        )
