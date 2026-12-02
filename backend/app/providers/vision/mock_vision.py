"""Mock 视觉 Provider：无外网/密钥时返回模板讲稿，保证流程可跑（§15 桩实现）。"""
from __future__ import annotations

from .base import VisionProvider


class MockVisionProvider(VisionProvider):
    name = "vision_mock"

    def script_from_image(self, image_path: str, hint: dict) -> str:
        page = hint.get("page_no", 1)
        return (
            f"这一页我们重点理解核心内容：首先把握整体结构，其次聚焦关键要点，"
            f"最后结合例子加深记忆。记住每个细节都很重要，确保关键信息不遗漏。"
            f"（Mock 讲稿 · 第{page}页）"
        )
