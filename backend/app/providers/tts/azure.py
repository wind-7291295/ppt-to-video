"""Azure TTS Provider 骨架（§5.6 / B.6 可选）。配置 AZURE_SPEECH_KEY / AZURE_SPEECH_REGION 后接入官方 SDK。"""
from __future__ import annotations

import os

from .base import TTSProvider, TTSVoice


class AzureTTSProvider(TTSProvider):
    name = "azure"

    def __init__(self) -> None:
        self.key = os.environ.get("AZURE_SPEECH_KEY", "")
        self.region = os.environ.get("AZURE_SPEECH_REGION", "eastasia")
        if not self.key:
            raise RuntimeError("Azure TTS 预留实现：请配置 AZURE_SPEECH_KEY")

    def synthesize(self, text: str, voice: str) -> bytes:
        raise NotImplementedError("Azure TTS 待接入（Microsoft.CognitiveServices.Speech / REST，附录 B.6）")

    def voices(self) -> list[TTSVoice]:
        return [
            TTSVoice(provider=self.name, voice="zh-CN-XiaoxiaoNeural", label="Azure 中文女声 · 晓晓"),
            TTSVoice(provider=self.name, voice="zh-CN-YunxiNeural", label="Azure 中文男声 · 云希"),
            TTSVoice(provider=self.name, voice="zh-CN-XiaoyiNeural", label="Azure 中文女声 · 晓伊"),
        ]
