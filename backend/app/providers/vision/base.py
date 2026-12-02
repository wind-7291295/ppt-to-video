"""视觉大模型 Provider 抽象（§5.3：无备注页看图生成讲稿）。"""
from __future__ import annotations

import abc


class VisionProvider(abc.ABC):
    name: str = "base"

    @abc.abstractmethod
    def script_from_image(self, image_path: str, hint: dict) -> str:
        """根据页面图片生成口播讲稿。

        hint: {"page_no": int, "estimated_seconds": int, "industry": str?}
        返回 ≤200 字的讲稿正文（§5.3 提示词约束）。
        """
