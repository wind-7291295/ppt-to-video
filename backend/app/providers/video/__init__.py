"""视频/生成 Provider 注册包。"""
from .base import VideoProvider, VideoResult
from .mock import MockVideoProvider
from .seedance import SeedanceProvider
from .seed3d import Seed3DProvider
from .kling import KlingProvider
from .runway import RunwayProvider
from .veo import VeoProvider

__all__ = [
    "VideoProvider",
    "VideoResult",
    "MockVideoProvider",
    "SeedanceProvider",
    "Seed3DProvider",
    "KlingProvider",
    "RunwayProvider",
    "VeoProvider",
]
