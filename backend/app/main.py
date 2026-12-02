"""FastAPI 入口（§8）：装配记忆服务、TaskRunner、路由与周期清理。

启动流程：
1. 目录初始化（uploads / artifacts / sqlite 父目录）；
2. SqliteStore + RedisMemory（无 Redis 自动降级，§6.3 核心）；
3. TaskRunner（LangGraph 构图 + checkpoint 落 SQLite，§4.2）；
4. 注册路由 + CORS；后台定时清理 HITL 超时任务（§4.3 24h → EXPIRED）。
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
from contextlib import asynccontextmanager

# 子进程 / 后续模块继承 UTF-8 模式（解释器启动前由启动脚本注入，此处兜底）
os.environ.setdefault("PYTHONUTF8", "1")
os.environ.setdefault("PYTHONIOENCODING", "utf-8")

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api import health, prefs, tasks, tts, upload
from .config import settings
from .graph.builder import TaskRunner
from .memory.redis_memory import RedisMemory
from .memory.sqlite_store import SqliteStore
from .providers import get_registry

# 强制标准输出/错误按 UTF-8 编码，避免中文日志在中文 Windows（GBK 控制台）下乱码
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    encoding="utf-8",
    stream=sys.stdout,
)


def _reconfigure_logger_streams() -> None:
    """兜底：把已挂到各 logger handler 上的流统一重配为 UTF-8。"""
    seen: set[int] = set()
    for _logger in logging.Logger.manager.loggerDict.values():
        if not isinstance(_logger, logging.Logger):
            continue
        for _handler in _logger.handlers:
            _stream = getattr(_handler, "stream", None)
            if _stream is not None and hasattr(_stream, "reconfigure"):
                if id(_stream) not in seen:
                    _stream.reconfigure(encoding="utf-8", errors="replace")
                    seen.add(id(_stream))


_reconfigure_logger_streams()
log = logging.getLogger("ppt2video.main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 1) 目录初始化
    for d in (settings.upload_root, settings.artifact_root):
        d.mkdir(parents=True, exist_ok=True)
    os.makedirs(str(settings.sqlite_path_obj.parent), exist_ok=True)

    # 2) 服务装配（registry 由 settings 自动选择 Mock / 真实，§5.6 / B.1）
    store = SqliteStore(settings.sqlite_path)
    memory = RedisMemory(settings.redis_url)
    runner = TaskRunner(store, memory)
    app.state.store, app.state.memory, app.state.runner = store, memory, runner

    # 启动即清理一次过期 HITL 任务
    cleaned = runner.cleanup_hitl_expired()
    log.info("启动完成: mock_mode=%s redis_degraded=%s 过期HITL清理=%s",
             settings.mock_enabled, memory.degraded, cleaned)

    # 3) 周期清理（§4.3：24h 未补齐 → EXPIRED；每 6h 一轮）
    async def _cleanup_loop():
        while True:
            await asyncio.sleep(6 * 3600)
            try:
                runner.cleanup_hitl_expired()
            except Exception as exc:  # noqa: BLE001
                log.warning("周期清理 HITL 失败: %r", exc)

    cleanup_task = asyncio.create_task(_cleanup_loop())
    try:
        yield
    finally:
        cleanup_task.cancel()
        runner.close()
        store.close()


app = FastAPI(
    title="PPT/PPTX 转视频智能 Agent",
    description="四要素上传 → HITL 校验 → PPT 拆图 → 讲稿生成 → Seedance 视频生成 → 合片（设计文档 v1.1）",
    version="0.1.0",
    lifespan=lifespan,
)

# 前端（8080）跨域访问（§11 部署同源反代，此处为本地开发兜底）
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:8080", "http://127.0.0.1:8080"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(upload.router)
app.include_router(tts.router)
app.include_router(tasks.router)
app.include_router(prefs.router)
app.include_router(health.router)


@app.get("/")
def root():
    from .api.common import ok

    return ok(
        {
            "service": "ppt-to-video-agent",
            "docs": "/docs",
            "health": "/api/health",
            "mock_mode": settings.mock_enabled,
        },
        message="PPT → 视频 Agent 后端运行中",
    )
