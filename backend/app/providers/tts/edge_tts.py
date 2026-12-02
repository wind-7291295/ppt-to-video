"""edge-tts TTS Provider（默认，附录 B.6：免费、本地可跑、中文自然）。

无网络或未安装 edge-tts 时，由 registry 使用 MockTTS（本地静音 wav）保证流程可跑。
"""
from __future__ import annotations

import asyncio
import io
import wave

import edge_tts

from .base import TTSProvider, TTSVoice

EDGE_VOICES: list[dict] = [
    {"voice": "zh-CN-XiaoxiaoNeural", "label": "中文女声 · 晓晓（温暖）"},
    {"voice": "zh-CN-XiaoyiNeural", "label": "中文女声 · 晓伊（活泼）"},
    {"voice": "zh-CN-YunxiNeural", "label": "中文男声 · 云希（阳光）"},
    {"voice": "zh-CN-YunjianNeural", "label": "中文男声 · 云健（磁性）"},
    {"voice": "zh-CN-YunyangNeural", "label": "中文男声 · 云扬（新闻）"},
    {"voice": "en-US-JennyNeural", "label": "英文女声 · Jenny"},
    {"voice": "en-US-GuyNeural", "label": "英文男声 · Guy"},
]


class EdgeTTSProvider(TTSProvider):
    name = "edge_tts"

    @staticmethod
    async def _collect(text: str, voice: str) -> bytes:
        communicate = edge_tts.Communicate(text, voice)
        data = bytearray()
        async for chunk in communicate.stream():
            if chunk.get("type") == "audio":
                data.extend(chunk.get("data") or b"")
        return bytes(data)

    def synthesize(self, text: str, voice: str) -> bytes:
        # 直接流式收集音频字节，不落临时文件：
        # Windows 上 NamedTemporaryFile 句柄未关闭时无法按路径再次打开，会 Errno 13。
        data = asyncio.run(self._collect(text, voice))
        if not data:
            raise RuntimeError("edge-tts 未返回音频数据")
        return data

    def voices(self) -> list[TTSVoice]:
        return [
            TTSVoice(provider=self.name, voice=v["voice"], label=v["label"])
            for v in EDGE_VOICES
        ]


class MockTTS(TTSProvider):
    """本地静音 WAV 桩：无外部依赖即可验证全链路配音行为。"""

    name = "mock_tts"

    def synthesize(self, text: str, voice: str) -> bytes:
        duration_s = max(0.4, min(8.0, len(text) / 8.0))  # 按字数估算时长
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(22050)
            w.writeframes(b"\x00\x00" * int(22050 * duration_s))
        return buf.getvalue()

    def voices(self) -> list[TTSVoice]:
        return [
            TTSVoice(provider=self.name, voice="silent-default", label="Mock 静音音色（演示）"),
        ]
