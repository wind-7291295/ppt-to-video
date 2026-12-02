"""Provider 抽象层（§5.6）：视频 / TTS / 视觉，统一注册表，流程编排零感知。"""
from .registry import (
    ProviderResult,
    Registry,
    TTSProvider,
    VideoProvider,
    VisionProvider,
    build_registry,
    get_registry,
    register_provider,
)
