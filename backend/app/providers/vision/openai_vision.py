"""视觉大模型看图生成讲稿（§5.3）：OpenAI 兼容接口（GPT-4o / Qwen-VL 等）。"""
from __future__ import annotations

import base64
from pathlib import Path

import httpx

from ...config import settings
from .base import VisionProvider

_SCRIPT_PROMPT = (
    "你是一名资深课程/产品讲解员。请根据这张 PPT 页面图片，撰写一段"
    "时长约 {estimated_seconds} 秒的口播讲稿：\n"
    "1. 只讲页面上的核心信息，不虚构数据；\n"
    "2. 语言自然口语化，适合语音合成；\n"
    "3. 输出 ≤ 200 字，直接给讲稿正文，不要任何解释。"
)


class OpenAIVisionProvider(VisionProvider):
    name = "vision_openai"

    def __init__(self, api_base: str | None = None, api_key: str | None = None,
                 model: str | None = None):
        self.api_base = (api_base or settings.vision_api_base).rstrip("/")
        self.api_key = api_key or settings.vision_api_key
        self.model = model or settings.vision_model
        if not (self.api_base and self.api_key):
            raise RuntimeError("视觉大模型未配置（VISION_API_BASE / VISION_API_KEY）")

    def script_from_image(self, image_path: str, hint: dict) -> str:
        suffix = Path(image_path).suffix.lower().lstrip(".")
        mime = "image/png" if suffix in ("png", "") else f"image/{suffix}"
        data_url = f"data:{mime};base64,{base64.b64encode(Path(image_path).read_bytes()).decode()}"
        prompt = _SCRIPT_PROMPT.format(
            estimated_seconds=hint.get("estimated_seconds", 20)
        )
        payload = {
            "model": self.model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "image_url", "image_url": {"url": data_url}},
                        {"type": "text", "text": prompt},
                    ],
                }
            ],
            "temperature": 0.7,
            "max_tokens": 400,
        }
        with httpx.Client(timeout=120) as client:
            resp = client.post(
                f"{self.api_base}/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json=payload,
            )
            resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"].strip()
