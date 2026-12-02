"""节点四单测（§5.4 / §15）：逐段生成、失败重试 ≤3、降级兜底。"""
from __future__ import annotations

import importlib
from pathlib import Path

from langgraph.types import Command

from app.providers import register_provider
from app.providers.video.base import VideoProvider, VideoResult

# nodes 包属性被同名函数覆盖，`import pkg.mod as x` 会拿到函数，需 importlib 取模块
vg = importlib.import_module("app.graph.nodes.video_generation")


class FakeVideoProvider(VideoProvider):
    """可编程视频桩：fail_times 次失败后成功。"""

    name = "fake_video"

    def __init__(self, fail_times: int = 0):
        self.fail_times = fail_times
        self.calls = 0

    def create_task(self, prompt, persona, bg, audio, duration=None) -> str:
        self.calls += 1
        return f"fake-{self.calls}"

    def query_status(self, task_id: str) -> VideoResult:
        if self.calls <= self.fail_times:
            return VideoResult(status="failed", error="simulated boom")
        return VideoResult(status="success", video_url=f"mock://{task_id}")

    def download_to(self, task_id: str, dest: str) -> str:
        Path(dest).write_bytes(b"fakevideo")
        return dest


def _scripts(n: int, tmp_env) -> list[dict]:
    audio_dir = Path(tmp_env["artifacts"]) / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    return [
        {"page_no": i, "image": f"/img/{i}.png", "script_text": f"第{i}页讲稿",
         "tts_audio": str(audio_dir / f"{i}.wav")}
        for i in range(1, n + 1)
    ]


class TestVideoGeneration:
    def test_all_segments_succeed(self, tmp_env, monkeypatch):
        provider = FakeVideoProvider(fail_times=0)
        register_provider(provider, kind="video", default=True)
        state = {
            "task_id": "t_ok",
            "persona_image": "/img/p.png",
            "background_image": "/img/b.png",
            "scripts": _scripts(2, tmp_env),
        }
        result = vg.video_generation(state)
        assert isinstance(result, Command)
        assert len(result.update["video_paths"]) == 2
        assert all(Path(p).exists() for p in result.update["video_paths"])
        assert result.update["degraded"] is False
        assert result.update["degraded_segments"] == []

    def test_all_retries_exhausted_then_degraded(self, tmp_env, monkeypatch):
        provider = FakeVideoProvider(fail_times=100)
        register_provider(provider, kind="video", default=True)
        # 每段最多重试 video_retry_max(3) 次 → 第 1 段失败 3 次后降级
        state = {
            "task_id": "t_bad",
            "persona_image": "/img/p.png",
            "background_image": "/img/b.png",
            "scripts": _scripts(1, tmp_env),
        }
        result = vg.video_generation(state)
        assert result.update["degraded"] is True
        assert result.update["degraded_segments"] == [1]
        assert len(result.update["video_paths"]) == 1
        # 降级片段路径存在（build_static_segment 已被 conftest 桩化）
        assert "fallback" in result.update["video_paths"][0]

    def test_retry_reaches_success(self, tmp_env, monkeypatch):
        provider = FakeVideoProvider(fail_times=2)  # 前 2 次失败，第 3 次成功（≤3 允许）
        register_provider(provider, kind="video", default=True)
        state = {
            "task_id": "t_retry",
            "persona_image": "/img/p.png",
            "background_image": "/img/b.png",
            "scripts": _scripts(1, tmp_env),
        }
        result = vg.video_generation(state)
        assert provider.calls == 3
        assert result.update["degraded"] is False

    def test_prompt_contains_script_and_page(self):
        prompt = vg.build_segment_prompt({"script_text": "讲稿内容abc"}, page_no=3)
        assert "讲稿内容abc" in prompt and "第 3 页" in prompt
