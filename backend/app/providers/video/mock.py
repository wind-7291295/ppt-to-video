"""Mock 视频 Provider：本地零外部依赖生成可合片的最小视频（开发/测试/无密钥跑通流程）。

- ffmpeg 可用：lavfi 生成 1s 黑屏 640x360 mp4（真实可合片）
- 兜底：写入占位文件（在真实 ffmpeg 合片环境下不会被采用，仅保证接口语义）
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid

from ...config import settings
from .base import VideoProvider, VideoResult


class MockVideoProvider(VideoProvider):
    name = "mock_video"

    def create_task(self, prompt: str, persona: str, bg: str, audio: str,
                    duration: float | None = None) -> str:
        return f"mock-{uuid.uuid4().hex[:12]}"

    def query_status(self, task_id: str) -> VideoResult:
        return VideoResult(status="success", video_url=f"mock://{task_id}")

    def download_to(self, task_id: str, dest: str) -> str:
        os.makedirs(os.path.dirname(os.path.abspath(dest)) or ".", exist_ok=True)
        ffmpeg = shutil.which(settings.ffmpeg_bin)
        if ffmpeg:
            subprocess.run(
                [ffmpeg, "-y", "-f", "lavfi", "-i", "color=c=black:s=640x360:d=1",
                 "-pix_fmt", "yuv420p", dest],
                check=True, capture_output=True, timeout=60,
            )
        else:
            with open(dest, "w", encoding="utf-8") as fh:
                fh.write(f"mock video placeholder {task_id}\n")
        return dest
