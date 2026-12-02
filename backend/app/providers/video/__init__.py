"""视频 Provider 注册包。"""
from .base import VideoProvider, VideoResult
from .mock import MockVideoProvider
from .seedance import SeedanceProvider
from .kling import KlingProvider
from .runway import RunwayProvider
from .veo import VeoProvider

__all__ = [
    "VideoProvider",
    "VideoResult",
    "MockVideoProvider",
    "SeedanceProvider",
    "KlingProvider",
    "RunwayProvider",
    "VeoProvider",
]
