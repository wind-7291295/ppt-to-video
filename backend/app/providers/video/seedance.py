"""Seedance（火山方舟）视频生成 Provider（附录 B，默认实现）。

- 异步任务接口：POST /api/v3/contents/generations/tasks → 轮询 GET .../tasks/{id} → 拉取 video_url
- 鉴权：Authorization: Bearer <ARK_API_KEY>（密钥仅存环境变量）
- 口播画中画模式：人物图（reference_image）+ 幻灯片页图（reference_image）+ 本段 edge-tts
  配音（reference_audio）；generate_audio=False，不使用模型自动配音，音轨以合片节点混流为准。
- 单段时长按配音 audio_duration 自适应，裁剪到模型合法区间（Seedance 2.0：4~15s）。
- 本地图片/音频转 base64 data URL 内联提交，无需对象存储（请求体 ≤64MB）。
"""
from __future__ import annotations

import base64
import mimetypes
from pathlib import Path
from typing import Optional

import httpx

from ...config import settings
from .base import ProviderFatalError, VideoProvider, VideoResult

_ENDPOINT = "contents/generations/tasks"

# 音频 data URL 的 MIME 需小写且与后缀对应
_AUDIO_MIME = {".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4"}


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

    def _raise_for_status(self, resp: httpx.Response) -> None:
        """按方舟错误体区分：可重试（429/5xx）与致命（鉴权/未开通/不存在）。"""
        if resp.status_code == 429:
            raise RuntimeError("Seedance 限流(429)，请稍后重试")
        try:
            err = (resp.json() or {}).get("error") or {}
        except Exception:  # noqa: BLE001
            err = {}
        code = err.get("code") or ""
        msg = err.get("message") or resp.text[:200]
        if resp.status_code in (401, 403):
            raise PermissionError(f"Seedance 鉴权失败({resp.status_code})：核对 ARK_API_KEY（附录 B.4）")
        if resp.status_code == 404:
            if code == "ModelNotOpen":
                raise ProviderFatalError(
                    f"视频模型 {self.model} 尚未开通：请在方舟控制台「开通管理」开通后再试。{msg}"
                )
            raise ProviderFatalError(f"模型/接入点不存在或无权限: {self.model}。{msg}")
        if resp.status_code >= 500:
            raise RuntimeError(f"Seedance 服务端 {resp.status_code}: {msg}")
        resp.raise_for_status()

    @staticmethod
    def _to_data_url(path: str, kind: str) -> str:
        """本地素材转 base64 data URL；公网 URL 原样透传。"""
        if path.startswith(("http://", "https://")):
            return path
        p = Path(path)
        if not p.is_file():
            raise RuntimeError(f"输入素材不存在: {path}")
        raw = p.read_bytes()
        if kind == "audio":
            mime = _AUDIO_MIME.get(p.suffix.lower()) or mimetypes.guess_type(str(p))[0] or "audio/mpeg"
        else:
            mime = mimetypes.guess_type(str(p))[0] or "image/png"
        return f"data:{mime};base64,{base64.b64encode(raw).decode()}"

    def create_task(self, prompt: str, persona: str, bg: str, audio: str,
                    duration: Optional[float] = None) -> str:
        content: list[dict] = [{"type": "text", "text": prompt}]
        if persona:
            content.append({
                "type": "image_url",
                "image_url": {"url": self._to_data_url(persona, "image")},
                "role": "reference_image",
            })
        if bg:
            content.append({
                "type": "image_url",
                "image_url": {"url": self._to_data_url(bg, "image")},
                "role": "reference_image",
            })
        if audio:
            content.append({
                "type": "audio_url",
                "audio_url": {"url": self._to_data_url(audio, "audio")},
                "role": "reference_audio",
            })

        target_duration = self.clamp_duration(
            duration,
            default=settings.video_duration,
            minimum=settings.segment_min_seconds,
            maximum=settings.segment_max_seconds,
        )
        payload = {
            "model": self.model,
            "content": content,
            # 关闭模型自动配音：人声以 edge-tts 合成的本段配音为准，避免两套声音重叠
            "generate_audio": False,
            "ratio": "16:9",
            "duration": target_duration,
            "watermark": True,
        }
        with httpx.Client(timeout=60) as client:
            resp = client.post(
                f"{self.base_url}/{_ENDPOINT}",
                headers=self._headers(),
                json=payload,
            )
            self._raise_for_status(resp)
        return resp.json()["id"]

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
        if status in ("success", "succeeded"):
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
