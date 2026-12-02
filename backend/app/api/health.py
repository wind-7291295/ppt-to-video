"""GET /api/health 健康检查（§8.1）：进程、Redis、SQLite 连通性探活。"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from ..config import settings
from ..memory.redis_memory import RedisMemory
from ..memory.sqlite_store import SqliteStore
from .common import get_memory, get_store, ok

router = APIRouter(prefix="/api")


@router.get("/health")
def health(
    store: SqliteStore = Depends(get_store),
    memory: RedisMemory = Depends(get_memory),
):
    sqlite_ok = True
    try:
        store.get_task_mirror("__probe__")
    except Exception:  # noqa: BLE001
        sqlite_ok = False

    return ok(
        {
            "process": "ok",
            "sqlite": "ok" if sqlite_ok else "error",
            "redis": "degraded(memory)" if memory.degraded else "ok",
            "mock_mode": settings.mock_enabled,
        },
        message="健康",
    )
