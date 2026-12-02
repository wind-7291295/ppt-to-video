"""短期记忆：Redis（§6.2），无 Redis 时降级为进程内实现（SQLite 兜底，保证本地可跑）。

Key 设计（§6.2）：
- session:{session_id}:ctx       会话上下文          TTL 7d
- task:{task_id}:state           任务全量 State 镜像   TTL 30d
- task:{task_id}:progress        进度(百分比+阶段+事件) TTL 30d
- session:{session_id}:recent    最近 10 个任务 zset   TTL 30d
"""
from __future__ import annotations

import json
import threading
import time
from typing import Any, Optional

SESSION_CTX_TTL = 7 * 24 * 3600
TASK_TTL = 30 * 24 * 3600
RECENT_LIMIT = 10


def session_ctx_key(session_id: str) -> str:
    return f"session:{session_id}:ctx"


def task_state_key(task_id: str) -> str:
    return f"task:{task_id}:state"


def task_progress_key(task_id: str) -> str:
    return f"task:{task_id}:progress"


def recent_key(session_id: str) -> str:
    return f"session:{session_id}:recent"


class NullMemory:
    """进程内降级实现（无 Redis 时）：线程安全 dict + TTL 检查。"""

    def __init__(self):
        self._data: dict[str, tuple[float, Any]] = {}
        self._lock = threading.RLock()  # 可重入：zadd_member/zrange_desc 内部复用 get()

    def _alive(self, key: str) -> bool:
        item = self._data.get(key)
        return item is not None and item[0] > time.time()

    def get(self, key: str) -> Optional[Any]:
        with self._lock:
            if not self._alive(key):
                self._data.pop(key, None)
                return None
            return self._data[key][1]

    def set(self, key: str, value: Any, ttl: int) -> None:
        with self._lock:
            self._data[key] = (time.time() + ttl, value)

    def delete(self, *keys: str) -> None:
        with self._lock:
            for k in keys:
                self._data.pop(k, None)

    def zadd_member(self, key: str, score: float, member: str, ttl: int) -> None:
        with self._lock:
            cur = self.get(key)
            if not isinstance(cur, dict):
                cur = {}
            cur[member] = score
            self._data[key] = (time.time() + ttl, cur)

    def zrange_desc(self, key: str, start: int, stop: int) -> list[str]:
        with self._lock:
            cur = self.get(key)
            if not isinstance(cur, dict):
                return []
            return [m for m, _ in sorted(cur.items(), key=lambda kv: kv[1], reverse=True)][
                start : stop + 1
            ]


class RedisMemory:
    """短期记忆主读写。连接失败自动降级到 NullMemory（写穿 SQLite 由上层负责）。"""

    def __init__(self, redis_url: str):
        self._client: Any = None
        self._degraded = False
        if redis_url:
            try:
                import redis  # 延迟导入：无 Redis 环境不阻塞应用启动

                pool = redis.ConnectionPool.from_url(redis_url, decode_responses=True)
                self._client = redis.Redis(connection_pool=pool)
                self._client.ping()  # 立即探测；失败则降级
            except Exception as exc:  # pragma: no cover - 环境相关
                print(f"[memory] Redis 不可用({exc!r})，降级为进程内实现 + SQLite 兜底")
                self._client = None
        if self._client is None:
            self._degraded = True
            self._client = NullMemory()

    @property
    def degraded(self) -> bool:
        return self._degraded

    # ---------- 会话上下文 ----------
    def save_session_ctx(self, session_id: str, ctx: dict) -> None:
        self._client.set(session_ctx_key(session_id), json.dumps(ctx, ensure_ascii=False), SESSION_CTX_TTL)

    def get_session_ctx(self, session_id: str) -> Optional[dict]:
        raw = self._client.get(session_ctx_key(session_id))
        if not raw:
            return None
        try:
            return json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            return None

    # ---------- 任务 State 镜像 ----------
    def save_task_state(self, task_id: str, state: dict) -> None:
        self._client.set(task_state_key(task_id), json.dumps(state, ensure_ascii=False, default=str), TASK_TTL)

    def get_task_state(self, task_id: str) -> Optional[dict]:
        raw = self._client.get(task_state_key(task_id))
        if not raw:
            return None
        try:
            return json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            return None

    # ---------- 任务进度 ----------
    def update_progress(self, task_id: str, progress: float, node: str, event: str) -> None:
        key = task_progress_key(task_id)
        cur = self._client.get(key)
        data = json.loads(cur) if cur else {}
        data.update({"progress": progress, "node": node, "event": event, "ts": time.time()})
        self._client.set(key, json.dumps(data, ensure_ascii=False), TASK_TTL)

    def get_progress(self, task_id: str) -> Optional[dict]:
        raw = self._client.get(task_progress_key(task_id))
        if not raw:
            return None
        try:
            return json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            return None

    # ---------- 最近任务（§6.2 LRU zset） ----------
    def push_recent(self, session_id: str, task_id: str) -> None:
        key = recent_key(session_id)
        if isinstance(self._client, NullMemory):
            self._client.zadd_member(key, time.time(), task_id, TASK_TTL)
            return
        # 真实 Redis：zadd 写入 + 截断最近 10 条 + 刷新 TTL（§6.2）
        self._client.zadd(key, {task_id: time.time()})
        self._client.zremrangebyrank(key, 0, -(RECENT_LIMIT + 1))
        self._client.expire(key, TASK_TTL)

    def list_recent(self, session_id: str, limit: int = RECENT_LIMIT) -> list[str]:
        key = recent_key(session_id)
        if isinstance(self._client, NullMemory):
            return self._client.zrange_desc(key, 0, limit - 1)
        return self._client.zrevrange(key, 0, limit - 1)

    # ---------- 清理 ----------
    def clear_task(self, task_id: str) -> None:
        self._client.delete(task_state_key(task_id), task_progress_key(task_id))

    def clear_session(self, session_id: str) -> None:
        self._client.delete(session_ctx_key(session_id), recent_key(session_id))
