"""Runway 视频 Provider 扩展骨架（§5.6 预留）。接入方式同 kling。"""
from __future__ import annotations

import os

from .base import VideoProvider, VideoResult


class RunwayProvider(VideoProvider):
    name = "runway"

    def __init__(self) -> None:
        self.api_key = os.environ.get("RUNWAY_API_KEY", "")
        if not self.api_key:
            raise RuntimeError("Runway 预留实现：请配置 RUNWAY_API_KEY")

    def create_task(self, prompt: str, persona: str, bg: str, audio: str) -> str:
        raise NotImplementedError("Runway Provider 待接入官方 API（设计文档 §13.2 / §5.6）")

    def query_status(self, task_id: str) -> VideoResult:
        raise NotImplementedError("Runway Provider 待接入官方 API")
