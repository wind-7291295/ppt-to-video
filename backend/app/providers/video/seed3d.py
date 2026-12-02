"""Seed3D（火山方舟）图生 3D Provider。

- 异步任务接口与 Seedance 同族：
  POST /api/v3/contents/generations/tasks → 轮询 GET .../tasks/{id} → 拉取 content.file_url
- 鉴权：Authorization: Bearer <ARK_API_KEY>（密钥仅存环境变量）
- 模型：doubao-seed3d-2.0（doubao-seed3d-2-0-260328），单张图片 + 文本参数；
  文本位只承载 `--subdivisionlevel / --fileformat` 参数，不支持自然语言生成指令。
- 产物是 3D 文件（zip 包，内含 glb/obj/usd/usdz），**不是视频**；
  下游若仍走视频合片（ffmpeg concat）流水线，需要另行适配产物类型。
"""
from __future__ import annotations

import base64
import mimetypes
from pathlib import Path

import httpx

from ...config import settings
from .base import VideoProvider, VideoResult

_ENDPOINT = "contents/generations/tasks"


class Seed3DProvider(VideoProvider):
    name = "seed3d"

    def __init__(self, api_key: str | None = None, base_url: str | None = None,
                 model: str | None = None):
        self.api_key = api_key or settings.ark_api_key
        self.base_url = (base_url or settings.ark_url).rstrip("/")
        self.model = model or settings.seed3d_model
        if not self.api_key:
            raise RuntimeError("缺少 ARK_API_KEY（附录 B.1），请配置火山引擎方舟 API Key 或启用 APP_MOCK")

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.api_key}"}

    @staticmethod
    def _to_image_url(path: str) -> str:
        """本地图片转 base64 data URL；公网 URL 原样透传。

        Seed3D 单张图片支持 URL 或 base64（data:image/<格式>;base64,...），
        本地素材无需再挂对象存储（区别于 Seedance 的 ARK_UPLOAD_DIR 方案）。
        """
        if path.startswith(("http://", "https://")):
            return path
        p = Path(path)
        if not p.is_file():
            raise RuntimeError(f"3D 输入图片不存在: {path}")
        mime = mimetypes.guess_type(str(p))[0] or "image/png"
        b64 = base64.b64encode(p.read_bytes()).decode()
        return f"data:{mime};base64,{b64}"

    def create_task(self, prompt: str, persona: str, bg: str, audio: str,
                    duration: float | None = None) -> str:
        image = persona or bg
        if not image:
            raise RuntimeError("Seed3D 图生 3D 必须传入一张人物图或背景图")
        # 文本位仅传模型参数（弱校验）；讲稿 prompt 不参与 3D 生成
        flags = (
            f"--subdivisionlevel {settings.seed3d_subdivision} "
            f"--fileformat {settings.seed3d_file_format}"
        )
        payload = {
            "model": self.model,
            "content": [
                {"type": "text", "text": flags},
                {"type": "image_url", "image_url": {"url": self._to_image_url(image)}},
            ],
        }
        with httpx.Client(timeout=60) as client:
            resp = client.post(
                f"{self.base_url}/{_ENDPOINT}",
                headers=self._headers(),
                json=payload,
            )
            if resp.status_code in (401, 403):
                raise PermissionError(f"Seed3D 鉴权失败({resp.status_code})：核对 ARK_API_KEY（附录 B.4）")
            if resp.status_code == 429:
                raise RuntimeError("Seed3D 限流(429)，请稍后重试")
            resp.raise_for_status()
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
        if status == "succeeded":
            url = self._extract_file_url(data.get("content"))
            return VideoResult(status="success", video_url=url,
                               usage=data.get("usage") or {})
        if status == "cancelled":
            return VideoResult(status="failed", error="任务被取消")
        # failed / 其他
        err = data.get("error") or "未知 3D 生成错误"
        return VideoResult(status="failed", error=str(err), usage=data.get("usage") or {})

    @staticmethod
    def _extract_file_url(content) -> str:
        """兼容 content 为 dict 或单元素列表两种返回结构。"""
        if isinstance(content, dict):
            return content.get("file_url") or ""
        if isinstance(content, list) and content:
            first = content[0]
            if isinstance(first, dict):
                return first.get("file_url") or ""
        return ""
