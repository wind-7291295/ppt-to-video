"""API 通用件：统一响应体（§8.4）与依赖注入。"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import Request

from ..graph.builder import TaskRunner
from ..memory.redis_memory import RedisMemory
from ..memory.sqlite_store import SqliteStore

# ========== 统一响应体（§8.4） ==========
CODE_OK = "OK"
CODE_MISSING_INPUT = "MISSING_INPUT"
CODE_NOT_FOUND = "NOT_FOUND"
CODE_PROVIDER_ERROR = "PROVIDER_ERROR"
CODE_FORBIDDEN = "FORBIDDEN"
CODE_INTERNAL = "INTERNAL"


def ok(data: Any = None, message: str = "操作成功") -> dict:
    return {"code": CODE_OK, "message": message, "data": data}


def err(code: str, message: str, data: Any = None, http_status: int = 400):
    from fastapi.responses import JSONResponse

    return JSONResponse(
        status_code=http_status,
        content={"code": code, "message": message, "data": data},
    )


# ========== 依赖注入（服务单例挂在 app.state） ==========
def get_store(request: Request) -> SqliteStore:
    return request.app.state.store


def get_memory(request: Request) -> RedisMemory:
    return request.app.state.memory


def get_runner(request: Request) -> TaskRunner:
    return request.app.state.runner
