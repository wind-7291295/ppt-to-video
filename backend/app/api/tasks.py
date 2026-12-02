"""任务路由（§8.1）：创建 / 查询 / resume / SSE 事件流 / 下载 / 取消 / 重试。"""
from __future__ import annotations

import asyncio
import json
import time
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, Header
from fastapi.responses import FileResponse, StreamingResponse

from ..config import settings
from ..graph.builder import TaskRunner
from ..graph.nodes.validate_input import _collect_missing, _field_valid
from ..graph.state import NodeName, TaskStatus, empty_state
from ..memory.redis_memory import RedisMemory
from ..memory.sqlite_store import SqliteStore
from ..providers import get_registry
from .common import (
    CODE_MISSING_INPUT,
    CODE_NOT_FOUND,
    err,
    get_memory,
    get_runner,
    get_store,
    ok,
)

router = APIRouter(prefix="/api/tasks")

_TASK_FIELDS = ["ppt_path", "persona_image", "background_image", "tts_choice"]


def _user_from_headers(x_session_id: Optional[str], x_user_id: Optional[str]) -> tuple[str, str]:
    return x_user_id or "anonymous", x_session_id or f"session-{uuid.uuid4().hex[:8]}"


@router.post("")
def create_task(
    body: dict,
    x_session_id: Optional[str] = Header(default=None),
    x_user_id: Optional[str] = Header(default=None),
    store: SqliteStore = Depends(get_store),
    memory: RedisMemory = Depends(get_memory),
    runner: TaskRunner = Depends(get_runner),
):
    """创建任务（§8.2）。

    - 请求字段缺失 → 照常建任务进图，validate_input 挂起 HITL（§9.2 时序），SSE 推 waiting_input；
    - 请求字段给值但无效（格式/不存在/未注册音色）→ 400 MISSING_INPUT 引导修正后重提。
    """
    user_id, session_id = _user_from_headers(x_session_id, x_user_id)
    registry = get_registry()

    # 快校验：给了值但无效的字段 → 400（§8.2 快速失败路径）
    invalid: dict[str, str] = {}
    for key in _TASK_FIELDS:
        if body.get(key):
            ok_flag, reason = _field_valid({key: body[key]}, key, registry=registry)
            if not ok_flag:
                invalid[key] = reason
    if invalid:
        return err(
            CODE_MISSING_INPUT,
            "以下要素无效，请修正后重新提交",
            {"missing": list(invalid), "reasons": invalid},
            http_status=400,
        )

    task_id = f"t_{uuid.uuid4().hex[:12]}"
    initial = empty_state(task_id, session_id, user_id)
    for key in _TASK_FIELDS:
        if body.get(key):
            initial[key] = body[key]
    # 会话上下文（§6.2）
    ctx = memory.get_session_ctx(session_id) or {}
    ctx.update({"current_task": task_id, "last_params": {k: v for k, v in initial.items() if v}})
    memory.save_session_ctx(session_id, ctx)
    store.save_session_context(session_id, ctx)

    # 镜像 PENDING（§4.4）→ 后台启动
    store.upsert_task_mirror(
        task_id, session_id, TaskStatus.PENDING,
        current_node=NodeName.VALIDATE, progress=0.0, state=initial,
    )
    runner.start(initial)

    return ok(
        {"task_id": task_id, "status": TaskStatus.PENDING,
         "missing": _missing_of(initial, registry)},
        message="任务已创建",
    )


def _missing_of(state: dict, registry) -> list[str]:
    try:
        missing, _ = _collect_missing(state, registry)
        return missing
    except Exception:  # noqa: BLE001
        return []


def _mirror_public(mirror: Optional[dict], memory: RedisMemory, store: SqliteStore) -> dict:
    """对外展示的任务视图（合并镜像 + Redis 进度）。"""
    if not mirror:
        return {}
    missing_raw = mirror.get("missing")
    missing = missing_raw if isinstance(missing_raw, list) else []
    out = {
        "task_id": mirror["task_id"],
        "session_id": mirror["session_id"],
        "status": mirror["status"],
        "current_node": mirror.get("current_node"),
        "progress": mirror.get("progress", 0),
        "missing": missing,
        "created_at": mirror.get("created_at"),
        "updated_at": mirror.get("updated_at"),
    }
    progress = memory.get_progress(mirror["task_id"])
    if progress:
        out["progress_detail"] = progress
    state = mirror.get("state_json")
    if state and isinstance(state, dict):
        out["final_video"] = state.get("final_video") or ""
        out["degraded"] = bool(state.get("degraded"))
        out["degraded_segments"] = state.get("degraded_segments") or []
        out["page_count"] = len(state.get("page_images") or [])
    if out["status"] in (TaskStatus.SUCCEEDED, TaskStatus.DEGRADED) and out.get("final_video"):
        out["video_url"] = f"/api/tasks/{mirror['task_id']}/video"
    if mirror.get("status") == TaskStatus.FAILED:
        out["error"] = (state or {}).get("error") if isinstance(state, dict) else None
    return out


@router.get("/{task_id}")
def get_task(
    task_id: str,
    store: SqliteStore = Depends(get_store),
    memory: RedisMemory = Depends(get_memory),
):
    """查询任务状态、进度、缺失清单、结果 URL（§8.1）。"""
    mirror = store.get_task_mirror(task_id)
    if not mirror:
        return err(CODE_NOT_FOUND, f"任务不存在: {task_id}", http_status=404)
    return ok(_mirror_public(mirror, memory, store), message="任务详情")


@router.post("/{task_id}/resume")
def resume_task(
    task_id: str,
    body: dict,
    store: SqliteStore = Depends(get_store),
    runner: TaskRunner = Depends(get_runner),
):
    """HITL 恢复：提交补齐的要素，resume 图继续执行（§8.1 / §4.3）。"""
    mirror = store.get_task_mirror(task_id)
    if not mirror:
        return err(CODE_NOT_FOUND, f"任务不存在: {task_id}", http_status=404)
    if mirror["status"] != TaskStatus.WAITING_INPUT:
        return err("INVALID_STATE", f"任务处于 {mirror['status']}，不可恢复（仅 WAITING_INPUT 可 resume）")
    fix_data = {k: v for k, v in body.items() if k in _TASK_FIELDS and v}
    if not fix_data:
        return err(CODE_MISSING_INPUT, "resume 需提供至少一个补齐要素（ppt_path/persona_image/background_image/tts_choice）")
    # 后台续跑：立即返回，进度/结果经 SSE 推送（§9.2，避免长任务阻塞 HTTP）
    runner.start_resume(task_id, fix_data)
    return ok({"status": TaskStatus.RUNNING, "task_id": task_id}, message="已恢复执行")


@router.get("/{task_id}/events")
async def task_events(
    task_id: str,
    store: SqliteStore = Depends(get_store),
    memory: RedisMemory = Depends(get_memory),
):
    """SSE 事件流（§8.3）：progress / waiting_input / success / failed。断线重连由 Last-Event-ID 语义兜底。"""
    mirror = store.get_task_mirror(task_id)
    if not mirror:
        return err(CODE_NOT_FOUND, f"任务不存在: {task_id}", http_status=404)

    async def event_stream():
        last_status: Optional[str] = None
        last_progress = -1.0
        yield f"event: connected\ndata: {{\"task_id\": \"{task_id}\"}}\n\n"
        while True:
            cur = store.get_task_mirror(task_id)
            if not cur:
                yield f"event: failed\ndata: {{\"error\": \"任务记录丢失\"}}\n\n"
                return
            status = cur["status"]
            progress = cur.get("progress") or 0.0
            changed = status != last_status or (progress - last_progress) >= 0.01
            if status == TaskStatus.WAITING_INPUT and status != last_status:
                missing = cur.get("missing") or []
                payload = json.dumps(
                    {"missing": missing, "node": cur.get("current_node")},
                    ensure_ascii=False,
                )
                yield f"event: waiting_input\ndata: {payload}\n\n"
            elif status in (TaskStatus.SUCCEEDED, TaskStatus.DEGRADED) and status != last_status:
                payload = json.dumps(
                    {
                        "video_url": f"/api/tasks/{task_id}/video",
                        "status": status,
                        "degraded": status == TaskStatus.DEGRADED,
                    },
                    ensure_ascii=False,
                )
                yield f"event: success\ndata: {payload}\n\n"
                return
            elif status == TaskStatus.FAILED and status != last_status:
                state = cur.get("state_json") if isinstance(cur.get("state_json"), dict) else {}
                payload = json.dumps(
                    {"error": (state or {}).get("error") or "任务失败",
                     "node": cur.get("current_node")},
                    ensure_ascii=False,
                )
                yield f"event: failed\ndata: {payload}\n\n"
                return
            elif status in (TaskStatus.CANCELLED, TaskStatus.EXPIRED) and status != last_status:
                payload = json.dumps(
                    {"status": status, "node": cur.get("current_node")},
                    ensure_ascii=False,
                )
                yield f"event: cancelled\ndata: {payload}\n\n"
                return
            elif changed:
                payload = json.dumps(
                    {"node": cur.get("current_node"), "progress": progress, "status": status},
                    ensure_ascii=False,
                )
                yield f"event: progress\ndata: {payload}\n\n"
            last_status, last_progress = status, progress
            # 心跳防断连
            yield ": heartbeat\n\n"
            await asyncio.sleep(1.0)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/{task_id}/video")
def download_video(
    task_id: str,
    store: SqliteStore = Depends(get_store),
):
    """下载最终视频（§8.1 / §8.3 success.video_url 指向此）。"""
    mirror = store.get_task_mirror(task_id)
    if not mirror:
        return err(CODE_NOT_FOUND, f"任务不存在: {task_id}", http_status=404)
    state = mirror.get("state_json")
    path = (state or {}).get("final_video") if isinstance(state, dict) else None
    if not path:
        return err("NOT_READY", "成片尚未生成", http_status=404)
    import os

    if not os.path.isfile(path):
        return err("NOT_FOUND", f"成片文件缺失: {path}", http_status=404)
    return FileResponse(path, media_type="video/mp4", filename=f"{task_id}.mp4")


@router.post("/{task_id}/cancel")
def cancel_task(
    task_id: str,
    store: SqliteStore = Depends(get_store),
    runner: TaskRunner = Depends(get_runner),
):
    """取消任务：清理中间产物与 Redis key（§8.1 / §10），状态 CANCELLED（§4.4）。"""
    mirror = store.get_task_mirror(task_id)
    if not mirror:
        return err(CODE_NOT_FOUND, f"任务不存在: {task_id}", http_status=404)
    runner.cancel(task_id, mirror.get("session_id"))
    return ok({"task_id": task_id, "status": TaskStatus.CANCELLED}, message="任务已取消")


@router.post("/{task_id}/retry")
def retry_task(
    task_id: str,
    store: SqliteStore = Depends(get_store),
    memory: RedisMemory = Depends(get_memory),
    runner: TaskRunner = Depends(get_runner),
):
    """失败任务重建并重跑（§8.1：FAILED → PENDING）：复制四要素生成新任务。"""
    mirror = store.get_task_mirror(task_id)
    if not mirror:
        return err(CODE_NOT_FOUND, f"任务不存在: {task_id}", http_status=404)
    state = mirror.get("state_json") or {}
    if not isinstance(state, dict) or not (state.get("ppt_path") or state.get("tts_choice")):
        state = {}
    new_task_id = f"t_{uuid.uuid4().hex[:12]}"
    initial = empty_state(
        new_task_id, mirror["session_id"], state.get("user_id") or "anonymous"
    )
    for key in _TASK_FIELDS:
        val = state.get(key)
        if val:
            initial[key] = val
    store.upsert_task_mirror(
        new_task_id, mirror["session_id"], TaskStatus.PENDING,
        current_node=NodeName.VALIDATE, progress=0.0, state=initial,
    )
    runner.start(initial)
    return ok({"task_id": new_task_id, "status": TaskStatus.PENDING,
               "retry_of": task_id}, message="已重建任务并重跑")
