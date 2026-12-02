"""SQLite 记忆层单测（§7）：会话快照、任务镜像、长期记忆、HITL 过期。"""
from __future__ import annotations

import sqlite3

from app.memory.sqlite_store import SqliteStore


def test_session_context_roundtrip(tmp_env):
    store: SqliteStore = tmp_env["store"]
    store.save_session_context("s1", {"current_task": "t_1", "last_tts_choice": "edge"})
    assert store.get_session_context("s1")["current_task"] == "t_1"
    store.snapshot_task_state("s1", {"task_id": "t_1", "page_images": ["/a.png"]})
    # 未覆盖 context（只更新 state_json）
    assert store.get_session_context("s1")["current_task"] == "t_1"


def test_task_mirror_upsert_and_update(tmp_env):
    store: SqliteStore = tmp_env["store"]
    store.upsert_task_mirror("t_1", "s1", "PENDING", current_node="validate_input", progress=0,
                             missing=["tts_choice"], state={"task_id": "t_1"})
    m = store.get_task_mirror("t_1")
    assert m["status"] == "PENDING" and m["missing"] == ["tts_choice"]
    store.update_task_status("t_1", "RUNNING", current_node="split_ppt", progress=0.3)
    m = store.get_task_mirror("t_1")
    assert m["status"] == "RUNNING" and m["current_node"] == "split_ppt" and m["progress"] == 0.3


def test_preferences_crud(tmp_env):
    store: SqliteStore = tmp_env["store"]
    store.set_user_preference("u1", "last_tts_choice", "edge_tts:zh-CN-XiaoxiaoNeural")
    assert store.get_user_preferences("u1")["last_tts_choice"].startswith("edge_tts")
    store.set_user_preference("u1", "style", "课程")
    assert len(store.get_user_preferences("u1")) == 2
    store.clear_user_preferences("u1")
    assert store.get_user_preferences("u1") == {}


def test_tts_preferences_ranked(tmp_env):
    store: SqliteStore = tmp_env["store"]
    store.record_tts_usage("u1", "edge_tts", "vA")
    store.record_tts_usage("u1", "edge_tts", "vA")
    store.record_tts_usage("u1", "azure", "vB")
    top = store.top_tts_preferences("u1")
    assert top[0]["voice"] == "vA" and top[0]["use_count"] == 2


def test_task_history_add_and_list(tmp_env):
    store: SqliteStore = tmp_env["store"]
    store.add_task_history({"task_id": "t_1", "user_id": "u1", "ppt_name": "a.pptx",
                            "page_count": 5, "status": "SUCCEEDED", "degraded": True})
    rows = store.list_task_history("u1")
    assert len(rows) == 1 and rows[0]["degraded"] == 1


def test_expire_waiting_inputs(tmp_env):
    store: SqliteStore = tmp_env["store"]
    store.upsert_task_mirror("t_old", "s1", "WAITING_INPUT")
    store.upsert_task_mirror("t_new", "s1", "WAITING_INPUT")
    # 手工把 t_old 的 updated_at 推到 25 小时前
    store._execute(
        "UPDATE task_mirror SET updated_at=datetime('now','-25 hours') WHERE task_id='t_old'")
    cleared = store.expire_waiting_inputs(hours=24)
    assert cleared == 1
    assert store.get_task_mirror("t_old")["status"] == "EXPIRED"
    assert store.get_task_mirror("t_new")["status"] == "WAITING_INPUT"
