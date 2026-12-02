"""长期记忆接口（§8.1）：GET/DELETE /api/me/preferences，前端表单回填（§6.3 / §9.1）。"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Header

from ..memory.sqlite_store import SqliteStore
from .common import get_store, ok

router = APIRouter(prefix="/api/me")


@router.get("/preferences")
def get_preferences(
    x_user_id: Optional[str] = Header(default=None),
    store: SqliteStore = Depends(get_store),
):
    """读取长期记忆（偏好 + TTS 频次 + 历史任务），供前端回填。"""
    user_id = x_user_id or "anonymous"
    return ok(
        {
            "user_id": user_id,
            "preferences": store.get_user_preferences(user_id),
            "tts_preferences": store.top_tts_preferences(user_id),
            "history": store.list_task_history(user_id, limit=50),
        },
        message="长期记忆",
    )


@router.delete("/preferences")
def clear_preferences(
    x_user_id: Optional[str] = Header(default=None),
    store: SqliteStore = Depends(get_store),
):
    """用户主动清除长期记忆（§6.3 职责二：可被用户清除）。"""
    user_id = x_user_id or "anonymous"
    store.clear_user_preferences(user_id)
    return ok({"user_id": user_id}, message="长期记忆已清除")
