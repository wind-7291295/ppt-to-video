"""SQLite 记忆存储（§6.3 / §7）。

职责一：短期记忆持久化（session_store / task_mirror，Redis 抖动时兜底回放）；
职责二：长期记忆（user_preferences / task_history / tts_preferences）。
LangGraph checkpoint 表由框架自动管理，不在此处建写。
"""
from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any, Optional

_SCHEMA = Path(__file__).parent / "schema.sql"


class SqliteStore:
    """线程安全的 SQLite 封装。"""

    def __init__(self, db_path: str | Path):
        self._path = Path(db_path)
        if self._path.parent and str(self._path.parent) != ".":
            self._path.parent.mkdir(parents=True, exist_ok=True)
        # check_same_thread=False + 全局锁：FastAPI 异步线程池安全访问；
        # timeout=30：与 LangGraph checkpoint 共用同一 DB 文件时避免写锁冲突（busy retry）
        self._conn = sqlite3.connect(str(self._path), check_same_thread=False, timeout=30)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._init_schema()

    # ---------- 基础 ----------
    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(_SCHEMA.read_text(encoding="utf-8"))
            self._conn.commit()

    def _execute(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self._conn.execute(sql, params)
            self._conn.commit()
            return cur

    def _query(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ---------- 短期记忆持久化（§6.3 职责一） ----------
    def save_session_context(self, session_id: str, context: dict) -> None:
        self._execute(
            """INSERT INTO session_store(session_id, context, state_json, updated_at)
               VALUES(?, ?, NULL, datetime('now'))
               ON CONFLICT(session_id) DO UPDATE SET
                 context=excluded.context, updated_at=datetime('now')""",
            (session_id, json.dumps(context, ensure_ascii=False)),
        )

    def get_session_context(self, session_id: str) -> Optional[dict]:
        row = self._query(
            "SELECT context FROM session_store WHERE session_id=?", (session_id,)
        )
        return json.loads(row[0]["context"]) if row else None

    def snapshot_task_state(self, session_id: str, state: dict) -> None:
        """任务 State 快照写穿（§6.3：状态变更写穿 session_store）。"""
        self._execute(
            """INSERT INTO session_store(session_id, context, state_json, updated_at)
               VALUES(?, '{}', ?, datetime('now'))
               ON CONFLICT(session_id) DO UPDATE SET
                 state_json=excluded.state_json, updated_at=datetime('now')""",
            (session_id, json.dumps(state, ensure_ascii=False, default=str)),
        )

    # ---------- task_mirror（§7，与 checkpoint 配合的进度镜像） ----------
    def upsert_task_mirror(
        self,
        task_id: str,
        session_id: str,
        status: str,
        current_node: Optional[str] = None,
        progress: float = 0.0,
        missing: Optional[list] = None,
        state: Optional[dict] = None,
    ) -> None:
        self._execute(
            """INSERT INTO task_mirror(task_id, session_id, status, current_node, progress,
                                       missing, state_json, created_at, updated_at)
               VALUES(?, ?, ?, ?, ?, ?, ?, datetime('now'), datetime('now'))
               ON CONFLICT(task_id) DO UPDATE SET
                 status=excluded.status,
                 current_node=excluded.current_node,
                 progress=excluded.progress,
                 missing=excluded.missing,
                 state_json=excluded.state_json,
                 updated_at=datetime('now')""",
            (
                task_id,
                session_id,
                status,
                current_node,
                progress,
                json.dumps(missing or [], ensure_ascii=False),
                json.dumps(state, ensure_ascii=False, default=str) if state else None,
            ),
        )

    def get_task_mirror(self, task_id: str) -> Optional[dict]:
        row = self._query(
            "SELECT * FROM task_mirror WHERE task_id=?", (task_id,)
        )
        if not row:
            return None
        r = dict(row[0])
        try:
            r["missing"] = json.loads(r["missing"]) if r["missing"] else []
        except (TypeError, json.JSONDecodeError):
            r["missing"] = []
        try:
            r["state_json"] = json.loads(r["state_json"]) if r["state_json"] else None
        except (TypeError, json.JSONDecodeError):
            r["state_json"] = None
        return r

    def update_task_status(
        self,
        task_id: str,
        status: str,
        current_node: Optional[str] = None,
        progress: Optional[float] = None,
        missing: Optional[list] = None,
        state: Optional[dict] = None,
        error: Optional[str] = None,
    ) -> None:
        if error is not None:
            state = dict(state or {})
            state["error"] = error
        sets, params = ["status=?", "updated_at=datetime('now')"], [status]
        if current_node is not None:
            sets.append("current_node=?")
            params.append(current_node)
        if progress is not None:
            sets.append("progress=?")
            params.append(progress)
        if missing is not None:
            sets.append("missing=?")
            params.append(json.dumps(missing, ensure_ascii=False))
        if state is not None:
            sets.append("state_json=?")
            params.append(json.dumps(state, ensure_ascii=False, default=str))
        params.append(task_id)
        self._execute(
            f"UPDATE task_mirror SET {', '.join(sets)} WHERE task_id=?", tuple(params)
        )

    # ---------- 长期记忆（§6.3 职责二） ----------
    def get_user_preferences(self, user_id: str) -> dict[str, str]:
        rows = self._query(
            "SELECT pref_key, pref_value FROM user_preferences WHERE user_id=?", (user_id,)
        )
        return {r["pref_key"]: r["pref_value"] for r in rows}

    def set_user_preference(self, user_id: str, pref_key: str, pref_value: str) -> None:
        self._execute(
            """INSERT INTO user_preferences(user_id, pref_key, pref_value, updated_at)
               VALUES(?, ?, ?, datetime('now'))
               ON CONFLICT(user_id, pref_key) DO UPDATE SET
                 pref_value=excluded.pref_value, updated_at=datetime('now')""",
            (user_id, pref_key, pref_value),
        )

    def clear_user_preferences(self, user_id: str) -> None:
        self._execute("DELETE FROM user_preferences WHERE user_id=?", (user_id,))

    def record_tts_usage(self, user_id: str, provider: str, voice: str) -> None:
        """TTS 使用频次累计（§7 tts_preferences）。"""
        self._execute(
            """INSERT INTO tts_preferences(user_id, provider, voice, use_count)
               VALUES(?, ?, ?, 1)
               ON CONFLICT(user_id, provider, voice) DO UPDATE SET
                 use_count=use_count+1""",
            (user_id, provider, voice),
        )

    def top_tts_preferences(self, user_id: str, limit: int = 5) -> list[dict]:
        rows = self._query(
            """SELECT provider, voice, use_count FROM tts_preferences
               WHERE user_id=? ORDER BY use_count DESC LIMIT ?""",
            (user_id, limit),
        )
        return [dict(r) for r in rows]

    def add_task_history(self, record: dict) -> None:
        self._execute(
            """INSERT INTO task_history(task_id, user_id, ppt_name, tts_choice, page_count,
                                        video_url, cost_estimate, status, degraded, error, created_at)
               VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
               ON CONFLICT(task_id) DO UPDATE SET
                 status=excluded.status, video_url=excluded.video_url,
                 cost_estimate=excluded.cost_estimate, degraded=excluded.degraded,
                 error=excluded.error""",
            (
                record.get("task_id", ""),
                record.get("user_id", ""),
                record.get("ppt_name"),
                record.get("tts_choice"),
                record.get("page_count"),
                record.get("video_url"),
                record.get("cost_estimate"),
                record.get("status"),
                int(bool(record.get("degraded"))),
                record.get("error"),
            ),
        )

    def list_task_history(self, user_id: str, limit: int = 50) -> list[dict]:
        rows = self._query(
            "SELECT * FROM task_history WHERE user_id=? ORDER BY created_at DESC LIMIT ?",
            (user_id, limit),
        )
        return [dict(r) for r in rows]

    def expire_waiting_inputs(self, hours: int) -> int:
        """HITL 挂起超时清理（§4.3：超过 hours 小时 → EXPIRED）。"""
        cur = self._execute(
            "UPDATE task_mirror SET status=?, updated_at=datetime('now') "
            "WHERE status=? AND updated_at <= datetime('now', ?)",
            ("EXPIRED", "WAITING_INPUT", f"-{hours} hours"),
        )
        return cur.rowcount

    # ---------- Redis 回放恢复（§6.3：Redis 重启后从 SQLite 回放） ----------
    def all_session_contexts(self) -> list[tuple[str, dict]]:
        rows = self._query("SELECT session_id, context FROM session_store")
        out = []
        for r in rows:
            try:
                out.append((r["session_id"], json.loads(r["context"])))
            except (TypeError, json.JSONDecodeError):
                continue
        return out
