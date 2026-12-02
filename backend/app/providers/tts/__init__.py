"""TTS Provider 注册包。"""
from .base import TTSProvider, TTSVoice
from .edge_tts import EdgeTTSProvider, MockTTS
from .azure import AzureTTSProvider
from .xfyun import XfyunTTSProvider

__all__ = [
    "TTSProvider",
    "TTSVoice",
    "EdgeTTSProvider",
    "MockTTS",
    "AzureTTSProvider",
    "XfyunTTSProvider",
]
