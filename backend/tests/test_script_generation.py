"""节点三单测（§5.3 / §15）：讲稿清洗、备注优先、视觉兜底、TTS 换音色重试。"""
from __future__ import annotations

import importlib
from pathlib import Path

from langgraph.types import Command

from app.graph.nodes.script_generation import clean_script
from app.providers import get_registry, register_provider
from app.providers.tts.base import TTSProvider, TTSVoice

# nodes 包属性被同名函数覆盖，`import pkg.mod as x` 会拿到函数，需 importlib 取模块
sg_mod = importlib.import_module("app.graph.nodes.script_generation")
script_generation = sg_mod.script_generation


class FlakyTTS(TTSProvider):
    """第一次合成抛错，第二次成功 —— 验证「换备选音色自动重试 1 次」（§10）。"""

    name = "flaky"
    fail_first = True

    def synthesize(self, text: str, voice: str) -> bytes:
        if self.fail_first:
            self.fail_first = False
            raise RuntimeError("mock network error")
        return b"RIFF....WAVEfake-audio"

    def voices(self) -> list[TTSVoice]:
        return [TTSVoice(provider=self.name, voice="v1", label="v1"),
                TTSVoice(provider=self.name, voice="v2", label="v2")]


class TestCleanScript:
    def test_strips_control_and_whitespace(self):
        raw = "第一页\t内容\x07控制符\r\n  第二行  "
        out = clean_script(raw)
        assert "\x07" not in out and "\t" not in out
        assert " " in out and "\n" not in out

    def test_empty(self):
        assert clean_script("  \t ") == ""


class TestScriptGeneration:
    def _setup(self, tmp_env, monkeypatch):
        # 桩掉音频探测与写盘（模块级 sg_mod 已通过 importlib 取得真实模块）
        monkeypatch.setattr(sg_mod, "probe_duration", lambda p: 2.5)
        images = tmp_env["root"] / "pages"
        images.mkdir()
        p1, p2 = images / "p1.png", images / "p2.png"
        p1.write_bytes(b"x")
        p2.write_bytes(b"x")
        return sg_mod, str(p1), str(p2)

    def test_note_priority_and_vision_fallback(self, tmp_env, monkeypatch):
        register_provider(FlakyTTS(), kind="tts", default=True)
        sg, p1, p2 = self._setup(tmp_env, monkeypatch)
        state = {
            "task_id": "t_1",
            "tts_choice": "flaky:v1",
            "page_images": [p1, p2],
            "page_notes": ["  这是备注原文  \n第二行 ", None],
        }
        result = script_generation(state)
        assert isinstance(result, Command)
        scripts = result.update["scripts"]
        # 第 1 页备注 1 片；第 2 页视觉讲稿较长，按字符预算拆成 2 片
        assert len(scripts) == 3
        assert scripts[0]["source"] == "note"
        assert scripts[0]["script_text"] == "这是备注原文 第二行"
        assert scripts[1]["source"] == "vision"           # 无备注 → 视觉 mock 生成
        assert any("Mock 讲稿" in s["script_text"] for s in scripts[1:])
        # 配音落盘 + 时长记录
        for s in scripts:
            assert Path(s["tts_audio"]).exists()
            assert s["audio_duration"] == 2.5

    def test_tts_retry_then_success(self, tmp_env, monkeypatch):
        flaky = FlakyTTS()
        register_provider(flaky, kind="tts", default=True)
        sg, p1, p2 = self._setup(tmp_env, monkeypatch)
        state = {
            "task_id": "t_2",
            "tts_choice": "flaky:v1",
            "page_images": [p1],
            "page_notes": [None],
        }
        script_generation(state)
        assert flaky.fail_first is False  # 已重试成功
