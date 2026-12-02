"""图级集成测试（§15）：正常流 / HITL 挂起→resume / 失败降级 / 取消 / 长期记忆沉淀。

全部外部能力桩化（conftest），LangGraph checkpoint 落独立临时 SQLite。
"""
from __future__ import annotations

import time
import zipfile
from pathlib import Path

import pytest

from app.graph.builder import TaskCancelled, TaskRunner
from app.graph.state import TaskStatus
from app.providers import register_provider
from app.providers.video.base import VideoProvider, VideoResult
from tests.test_video_generation import FakeVideoProvider


def _make_pptx(path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
    return str(path)


def _make_image(path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x89PNG\r\n\x1a\n")
    return str(path)


def _valid_state(tmp_path: Path) -> dict:
    return {
        "task_id": "t-int-1",
        "session_id": "s-int-1",
        "user_id": "u-int-1",
        "ppt_path": _make_pptx(tmp_path / "upload" / "demo.pptx"),
        "persona_image": _make_image(tmp_path / "upload" / "persona.png"),
        "background_image": _make_image(tmp_path / "upload" / "bg.jpg"),
        "tts_choice": "mock_tts:silent-default",
    }


def _runner(tmp_env, tmp_path) -> TaskRunner:
    return TaskRunner(
        tmp_env["store"], tmp_env["memory"],
        checkpointer_path=str(tmp_path / "ckpt.db"),
    )


@pytest.fixture(autouse=True)
def _use_success_video(tmp_env, tmp_path):
    """默认注入成功型视频桩，供多数用例使用；降级用例自行覆写。"""
    register_provider(FakeVideoProvider(fail_times=0), kind="video", default=True)
    yield


class TestFullGraph:
    def test_normal_flow_succeeds(self, tmp_env, tmp_path):
        runner = _runner(tmp_env, tmp_path)
        state = _valid_state(tmp_path)
        result = runner.execute(state)
        assert result["completed"] is True
        assert result["state"]["validated"] is True
        assert result["state"]["degraded"] is False
        assert Path(result["state"]["final_video"]).exists()

        mirror = tmp_env["store"].get_task_mirror("t-int-1")
        assert mirror["status"] == TaskStatus.SUCCEEDED
        assert mirror["progress"] == 1.0
        # 长期记忆沉淀（§6.3 职责二 / §5.5 结果登记）
        prefs = tmp_env["store"].get_user_preferences("u-int-1")
        assert prefs["last_tts_choice"] == "mock_tts:silent-default"
        history = tmp_env["store"].list_task_history("u-int-1")
        assert history and history[0]["task_id"] == "t-int-1"
        recent = tmp_env["memory"].list_recent("s-int-1")
        assert "t-int-1" in recent

    def test_hitl_waiting_and_resume(self, tmp_env, tmp_path):
        runner = _runner(tmp_env, tmp_path)
        state = _valid_state(tmp_path)
        # 缺 3 项：只有 PPT
        for k in ("persona_image", "background_image", "tts_choice"):
            state.pop(k)
        result = runner.execute(state)
        assert result["completed"] is False  # interrupt() 挂起（§4.3）

        mirror = tmp_env["store"].get_task_mirror("t-int-1")
        assert mirror["status"] == TaskStatus.WAITING_INPUT
        assert set(mirror["missing"]) == {"persona_image", "background_image", "tts_choice"}

        # resume 补齐（§4.2 Command(resume=...)）
        fix = {
            "persona_image": _make_image(tmp_path / "upload" / "persona2.png"),
            "background_image": _make_image(tmp_path / "upload" / "bg2.jpg"),
            "tts_choice": "mock_tts:silent-default",
        }
        result = runner.resume("t-int-1", fix)
        assert result["completed"] is True
        assert result["state"]["validated"] is True
        assert result["state"]["persona_image"] == fix["persona_image"]
        mirror = tmp_env["store"].get_task_mirror("t-int-1")
        assert mirror["status"] == TaskStatus.SUCCEEDED

    def test_resume_on_non_waiting_raises(self, tmp_env, tmp_path):
        runner = _runner(tmp_env, tmp_path)
        runner.execute(_valid_state(tmp_path))
        with pytest.raises(RuntimeError, match="未处于挂起状态"):
            runner.resume("t-int-1", {"tts_choice": "mock_tts:silent-default"})

    def test_degraded_when_video_exhausts(self, tmp_env, tmp_path):
        register_provider(FakeVideoProvider(fail_times=999), kind="video", default=True)
        runner = _runner(tmp_env, tmp_path)
        result = runner.execute(_valid_state(tmp_path))
        assert result["completed"] is True
        assert result["state"]["degraded"] is True
        # 桩拆图为 2 页；长讲稿按片拆分，所有分片重试耗尽后都走静态兜底
        assert set(result["state"]["degraded_segments"]) == {1, 2}
        assert len(result["state"]["degraded_segments"]) == len(result["state"]["scripts"])
        mirror = tmp_env["store"].get_task_mirror("t-int-1")
        # DEGRADED → SUCCEEDED 且携带 degraded 标记（§4.4）
        assert mirror["status"] == TaskStatus.DEGRADED
        assert "t-int-1" in [h["task_id"] for h in tmp_env["store"].list_task_history("u-int-1")]

    def test_cancel_prevents_continuation(self, tmp_env, tmp_path):
        runner = _runner(tmp_env, tmp_path)
        runner.cancel("t-int-1")
        with pytest.raises(TaskCancelled):
            runner.execute(_valid_state(tmp_path))
        mirror = tmp_env["store"].get_task_mirror("t-int-1")
        assert mirror["status"] == TaskStatus.CANCELLED
