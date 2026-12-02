"""Seedance（火山方舟 / 即梦）视频生成 Provider（附录 B，默认实现）。

- 异步任务接口：POST /api/v3/contents/generations/tasks → 轮询 GET .../tasks/{id} → 拉取 video_url
- 鉴权：Authorization: Bearer <ARK_API_KEY>（密钥仅存环境变量）
- 幂等容错：429/5xx 由调用方（节点）按附录 B.4 退避重试
"""
from __future__ import annotations

import os
from pathlib import Path

import httpx

from ...config import settings
from .base import VideoProvider, VideoResult

_ENDPOINT = "contents/generations/tasks"


class SeedanceProvider(VideoProvider):
    name = "seedance"

    def __init__(self, api_key: str | None = None, base_url: str | None = None,
                 model: str | None = None):
        self.api_key = api_key or settings.ark_api_key
        self.base_url = (base_url or settings.ark_url).rstrip("/")
        self.model = model or settings.ark_model
        if not self.api_key:
            raise RuntimeError("缺少 ARK_API_KEY（附录 B.1），请配置火山引擎方舟 API Key 或启用 APP_MOCK")

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.api_key}"}

    @staticmethod
    def _to_external_url(path: str) -> str:
        """本地素材转可访问 URL（附录 B.2 content.image_url/audio_url）。"""
        if path.startswith(("http://", "https://")):
            return path
        base = settings.ark_upload_dir
        if not base:
            raise RuntimeError("素材为本地路径，请配置 ARK_UPLOAD_DIR（对象存储/静态资源可访问地址前缀）")
        return f"{base.rstrip('/')}/{Path(path).name}"

    def create_task(self, prompt: str, persona: str, bg: str, audio: str) -> str:
        content = [{"type": "text", "text": prompt}]
        if persona:
            content.append({"type": "image_url", "image_url": {"url": self._to_external_url(persona)}})
        if bg:
            content.append({"type": "image_url", "image_url": {"url": self._to_external_url(bg)}})
        if audio:
            content.append({"type": "audio_url", "audio_url": {"url": self._to_external_url(audio)}})
        payload = {
            "model": self.model,
            "content": content,
            "parameters": {
                "size": "1920x1080",
                "fps": 24,
                "duration": settings.video_duration or 8,
                "watermark": True,
                "negative_prompt": "文字闪烁、画面抖动、肢体畸变",
            },
        }
        with httpx.Client(timeout=60) as client:
            resp = client.post(
                f"{self.base_url}/{_ENDPOINT}",
                headers=self._headers(),
                json=payload,
            )
            if resp.status_code in (401, 403):
                raise PermissionError(f"Seedance 鉴权失败({resp.status_code})：核对 ARK_API_KEY（附录 B.4）")
            if resp.status_code == 429:
                raise RuntimeError("Seedance 限流(429)，请稍后重试")
            resp.raise_for_status()
        data = resp.json()
        return data["id"]

    def query_status(self, task_id: str) -> VideoResult:
        with httpx.Client(timeout=30) as client:
            resp = client.get(
                f"{self.base_url}/{_ENDPOINT}/{task_id}",
                headers=self._headers(),
            )
            if resp.status_code == 429:
                # 交给节点按指数退避处理（附录 B.4）
                return VideoResult(status="running", error="429 rate limited")
            resp.raise_for_status()
        data = resp.json()
        status = data.get("status", "queued")
        if status in ("queued", "running"):
            return VideoResult(status="running")
        if status == "success":
            url = ""
            for item in data.get("content", []):
                if item.get("type") == "video_url":
                    url = item["video_url"]["url"]
                    break
            return VideoResult(status="success", video_url=url,
                               usage=data.get("usage") or {})
        if status == "cancelled":
            return VideoResult(status="failed", error="任务被取消")
        # failed / 其他
        err = data.get("error") or "未知生成错误"
        return VideoResult(status="failed", error=str(err), usage=data.get("usage") or {})
