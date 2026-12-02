"""GET /api/tts/options（§8.1 / B.6）：可选 TTS 列表（provider+voice+试听），前端下拉。"""
from __future__ import annotations

from fastapi import APIRouter

from ..providers import get_registry
from .common import ok

router = APIRouter(prefix="/api")


@router.get("/tts/options")
def tts_options():
    return ok(
        {
            "options": get_registry().tts_options(),
            "default": get_registry().default_tts,
        },
        message="TTS 音色列表",
    )
