"""TTS Provider 抽象（§5.6 / 附录 B.6）。"""
from __future__ import annotations

import abc
from dataclasses import dataclass


@dataclass
class TTSVoice:
    provider: str
    voice: str
    label: str
    preview_url: str = ""   # 可选：试听地址（§9.1 / B.6）


class TTSProvider(abc.ABC):
    name: str = "base"

    @abc.abstractmethod
    def synthesize(self, text: str, voice: str) -> bytes:
        """合成语音，返回音频字节（mp3/wav）。voice 为该 provider 下的音色 id。"""

    @abc.abstractmethod
    def voices(self) -> list[TTSVoice]:
        """该 provider 支持的音色列表（供 GET /api/tts/options）。"""
