"""Kling（可灵）视频 Provider 扩展骨架（§5.6 预留）。

保持统一 VideoProvider 接口：接入时补齐 create_task / query_status / download_to，
官方 API 与鉴权同附录 B 的异步任务模式（提交 → 轮询 → 拉取）。未配置密钥时构造抛错。
"""
from __future__ import annotations

import os

from .base import VideoProvider, VideoResult


class KlingProvider(VideoProvider):
    name = "kling"

    def __init__(self) -> None:
        self.api_key = os.environ.get("KLING_API_KEY", "")
        if not self.api_key:
            raise RuntimeError("Kling 预留实现：请配置 KLING_API_KEY；正式接入见官方 API 文档")

    def create_task(self, prompt: str, persona: str, bg: str, audio: str) -> str:
        raise NotImplementedError("Kling Provider 待接入官方 API（设计文档 §13.2 / §5.6）")

    def query_status(self, task_id: str) -> VideoResult:
        raise NotImplementedError("Kling Provider 待接入官方 API")
