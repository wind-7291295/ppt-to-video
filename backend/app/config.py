"""应用配置：全部来自环境变量，密钥严禁写入代码仓库（设计文档附录 B.1）。"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

# 默认需要配置的密钥（缺失时自动启用 Mock 桩，保证本地可跑通）
ARK_API_KEY = os.environ.get("ARK_API_KEY", "")


@dataclass(frozen=True)
class Settings:
    """集中管理环境变量。所有值带默认值，便于本地开发与测试。"""

    # —— 基础设施 ——
    redis_url: str = os.environ.get("REDIS_URL", "")
    sqlite_path: str = os.environ.get("SQLITE_PATH", "./data/memory.db")

    # —— 文件目录 ——
    upload_dir: str = os.environ.get("UPLOAD_DIR", "./data/uploads")
    artifact_dir: str = os.environ.get("ARTIFACT_DIR", "./data/artifacts")

    # —— 外部二进制 ——
    libreoffice_bin: str = os.environ.get("LIBREOFFICE_BIN", "libreoffice")
    poppler_bin: str = os.environ.get("POPPLER_BIN", "pdftoppm")
    ffmpeg_bin: str = os.environ.get("FFMPEG_BIN", "ffmpeg")

    # —— Provider 选择（§3 / §5.6 / §11）——
    video_provider: str = os.environ.get("VIDEO_PROVIDER", "seedance")
    tts_provider: str = os.environ.get("TTS_PROVIDER", "edge_tts")

    # —— Seedance / 火山方舟（附录 B）——
    ark_api_key: str = ARK_API_KEY
    ark_url: str = os.environ.get("ARK_URL", "https://ark.cn-beijing.volces.com/api/v3")
    ark_model: str = os.environ.get("ARK_MODEL", "seedance-1-5-pro")
    ark_upload_dir: str = os.environ.get("ARK_UPLOAD_DIR", "")  # 图片/音频的外部可访问地址前缀

    # —— 视觉大模型（§5.3 看图生成讲稿，OpenAI 兼容端点）——
    vision_api_base: str = os.environ.get("VISION_API_BASE", "")
    vision_api_key: str = os.environ.get("VISION_API_KEY", "")
    vision_model: str = os.environ.get("VISION_MODEL", "gpt-4o")

    # —— 行为开关 ——
    app_mock: bool = os.environ.get("APP_MOCK", "0") in ("1", "true", "TRUE")
    hitl_expire_hours: int = int(os.environ.get("HITL_EXPIRE_HOURS", "24"))  # §4.3
    max_ppt_size: int = int(os.environ.get("MAX_PPT_SIZE", str(200 * 1024 * 1024)))  # §9.3
    max_image_size: int = int(os.environ.get("MAX_IMAGE_SIZE", str(20 * 1024 * 1024)))
    video_retry_max: int = int(os.environ.get("VIDEO_RETRY_MAX", "3"))          # ﾧ10
    video_timeout_s: int = int(os.environ.get("VIDEO_TIMEOUT_S", str(15 * 60)))  # 附录 B.3
    video_duration: int = int(os.environ.get("VIDEO_DURATION", "8"))             # 单段时长秒，附录 B.2

    # 派生路径（延迟计算）
    @property
    def upload_root(self) -> Path:
        return Path(self.upload_dir).resolve()

    @property
    def artifact_root(self) -> Path:
        return Path(self.artifact_dir).resolve()

    @property
    def sqlite_path_obj(self) -> Path:
        return Path(self.sqlite_path).resolve()

    @property
    def mock_enabled(self) -> bool:
        """未配置任何外部密钥时自动进入 Mock 模式，保证全流程可离线跑通。"""
        return self.app_mock or not self.ark_api_key


settings = Settings()
