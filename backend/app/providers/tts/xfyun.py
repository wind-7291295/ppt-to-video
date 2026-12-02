"""讯飞 TTS Provider 骨架（§5.6 / B.6 可选）。配置 XFYUN_* 后接入讯飞开放平台 SDK（WebSocket）。"""
from __future__ import annotations

import os

from .base import TTSProvider, TTSVoice


class XfyunTTSProvider(TTSProvider):
    name = "xfyun"

    def __init__(self) -> None:
        self.app_id = os.environ.get("XFYUN_APP_ID", "")
        self.api_key = os.environ.get("XFYUN_API_KEY", "")
        self.api_secret = os.environ.get("XFYUN_API_SECRET", "")
        if not (self.app_id and self.api_key and self.api_secret):
            raise RuntimeError("讯飞 TTS 预留实现：请配置 XFYUN_APP_ID / XFYUN_API_KEY / XFYUN_API_SECRET")

    def synthesize(self, text: str, voice: str) -> bytes:
        raise NotImplementedError("讯飞 TTS 待接入（WebSocket 流式接口，附录 B.6）")

    def voices(self) -> list[TTSVoice]:
        return [
            TTSVoice(provider=self.name, voice="x4_yezi", label="讯飞女声 · 叶子"),
            TTSVoice(provider=self.name, voice="x4_lingfei", label="讯飞男声 · 凌飞"),
        ]
