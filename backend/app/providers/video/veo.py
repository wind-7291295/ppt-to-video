"""Google Veo 视频 Provider 扩展骨架（§5.6 预留）。接入方式同 kling。"""
from __future__ import annotations

import os

from .base import VideoProvider, VideoResult


class VeoProvider(VideoProvider):
    name = "veo"

    def __init__(self) -> None:
        self.api_key = os.environ.get("VEO_API_KEY", "")
        if not self.api_key:
            raise RuntimeError("Veo 预留实现：请配置 VEO_API_KEY")

    def create_task(self, prompt: str, persona: str, bg: str, audio: str) -> str:
        raise NotImplementedError("Veo Provider 待接入官方 API（设计文档 §13.2 / §5.6）")

    def query_status(self, task_id: str) -> VideoResult:
        raise NotImplementedError("Veo Provider 待接入官方 API")
