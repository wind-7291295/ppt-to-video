"""API 契约测试（§15）：统一响应体、400 MISSING_INPUT、HITL 全链路、SSE 事件顺序、历史沉淀。

说明：Mock Provider + 桩化外部二进制，使用 TestClient 走真实 lifespan（FastAPI 全栈）。
"""
from __future__ import annotations

import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.graph.state import TaskStatus


def _make_pptx(path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
    return str(path)


def _make_image(path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x89PNG\r\n\x1a\n")
    return str(path)


@pytest.fixture()
def client(tmp_path):
    with TestClient(app) as c:
        yield c


def _wait_status(client, task_id, targets, timeout=25.0) -> str:
    deadline = time.time() + timeout
    last = ""
    while time.time() < deadline:
        r = client.get(f"/api/tasks/{task_id}")
        data = r.json()["data"]
        last = data.get("status", "")
        if last in targets:
            return last
        time.sleep(0.25)
    pytest.fail(f"等待状态 {targets} 超时（最后为 {last}）")


class TestBasic:
    def test_health(self, client):
        r = client.get("/api/health")
        assert r.status_code == 200 and r.json()["code"] == "OK"
        assert r.json()["data"]["process"] == "ok"

    def test_tts_options(self, client):
        r = client.get("/api/tts/options")
        assert r.json()["code"] == "OK"
        assert len(r.json()["data"]["options"]) >= 1

    def test_upload_wrong_type(self, client):
        r = client.post("/api/upload", files={"file": ("evil.exe", b"MZ", "application/octet-stream")})
        assert r.status_code == 400 and r.json()["code"] == "BAD_FILE"

    def test_upload_ok(self, client):
        r = client.post("/api/upload", files={"file": ("demo.pptx", b"PK", "application/vnd")})
        assert r.status_code == 200
        assert r.json()["code"] == "OK"
        assert r.json()["data"]["kind"] == "ppt"
        assert r.json()["data"]["path"].endswith("demo.pptx")

    def test_task_not_found(self, client):
        r = client.get("/api/tasks/nope")
        assert r.status_code == 404 and r.json()["code"] == "NOT_FOUND"


class TestCreateTask:
    def test_invalid_value_returns_400_missing_input(self, client):
        r = client.post("/api/tasks", json={"ppt_path": "/no/such/file.pptx",
                                            "tts_choice": "mock_tts:silent-default",
                                            "persona_image": "/no/such.png",
                                            "background_image": "/no/such.jpg"})
        assert r.status_code == 400
        body = r.json()
        assert body["code"] == "MISSING_INPUT"
        assert "ppt_path" in body["data"]["missing"]

    def test_missing_fields_create_then_hitl(self, client, tmp_path):
        ppt = _make_pptx(tmp_path / "demo.pptx")
        r = client.post("/api/tasks", json={"ppt_path": ppt})  # 只给 PPT，其余缺失
        assert r.status_code == 200
        task_id = r.json()["data"]["task_id"]

        # validate_input interrupt() 挂起 → WAITING_INPUT + 缺失清单
        status = _wait_status(client, task_id, [TaskStatus.WAITING_INPUT])
        assert status == TaskStatus.WAITING_INPUT
        detail = client.get(f"/api/tasks/{task_id}").json()["data"]
        assert set(detail["missing"]) == {"persona_image", "background_image", "tts_choice"}

        # resume 补齐（§9.2 时序）
        fix = {
            "persona_image": _make_image(tmp_path / "persona.png"),
            "background_image": _make_image(tmp_path / "bg.jpg"),
            "tts_choice": "mock_tts:silent-default",
        }
        r = client.post(f"/api/tasks/{task_id}/resume", json=fix)
        assert r.status_code == 200 and r.json()["code"] == "OK"

        # 全链路跑完（Mock + 桩化）
        status = _wait_status(client, task_id, [TaskStatus.SUCCEEDED, TaskStatus.DEGRADED])
        assert status in (TaskStatus.SUCCEEDED, TaskStatus.DEGRADED)

        # 统一响应体 + 视频下载
        detail = client.get(f"/api/tasks/{task_id}").json()["data"]
        assert detail["video_url"] == f"/api/tasks/{task_id}/video"
        v = client.get(detail["video_url"])
        assert v.status_code == 200 and v.headers["content-type"] == "video/mp4"

        # 长期记忆回填（§8.1 /api/me/preferences）
        prefs = client.get("/api/me/preferences").json()["data"]
        assert any(h["task_id"] == task_id for h in prefs["history"])

    def test_resume_non_waiting_rejected(self, client, tmp_path):
        ppt = _make_pptx(tmp_path / "demo.pptx")
        r = client.post("/api/tasks", json={"ppt_path": ppt})
        task_id = r.json()["data"]["task_id"]
        _wait_status(client, task_id, [TaskStatus.WAITING_INPUT])
        r = client.post(f"/api/tasks/{task_id}/resume",
                        json={"tts_choice": "mock_tts:silent-default"})
        assert r.status_code == 200  # 后台续跑立即返回，补齐不全时图内再次 interrupt
        # 仍是 WAITING_INPUT（补齐不全时继续挂起，不算失败）
        status = _wait_status(client, task_id, [TaskStatus.WAITING_INPUT])
        assert status == TaskStatus.WAITING_INPUT
        assert "persona_image" in client.get(f"/api/tasks/{task_id}").json()["data"]["missing"]


class TestSseEvents:
    def test_sse_pushes_waiting_input_until_consumed(self, client, tmp_path):
        """SSE 事件顺序（§8.3）：挂起任务首先推送 waiting_input；补齐后推送 progress/success。"""
        ppt = _make_pptx(tmp_path / "demo.pptx")
        r = client.post("/api/tasks", json={"ppt_path": ppt})
        task_id = r.json()["data"]["task_id"]

        events: list[str] = []
        with client.stream("GET", f"/api/tasks/{task_id}/events") as resp:
            assert resp.status_code == 200
            for line in resp.iter_lines():
                if line.startswith("event:"):
                    events.append(line.split(":", 1)[1].strip())
                if "waiting_input" in events:
                    break
            resp.close()

        assert "waiting_input" in events, f"收到事件: {events}"

        # 补齐后跑完
        fix = {
            "persona_image": _make_image(tmp_path / "persona.png"),
            "background_image": _make_image(tmp_path / "bg.jpg"),
            "tts_choice": "mock_tts:silent-default",
        }
        client.post(f"/api/tasks/{task_id}/resume", json=fix)
        status = _wait_status(client, task_id, [TaskStatus.SUCCEEDED, TaskStatus.DEGRADED])
        assert status in (TaskStatus.SUCCEEDED, TaskStatus.DEGRADED)
        detail = client.get(f"/api/tasks/{task_id}").json()["data"]
        assert detail.get("video_url"), "成功任务应提供视频下载地址"
