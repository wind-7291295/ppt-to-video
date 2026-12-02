-- ========== 短期记忆持久化（§6.3 职责一：Redis 兜底恢复）==========
CREATE TABLE IF NOT EXISTS session_store (
    session_id  TEXT PRIMARY KEY,          -- 会话 ID
    context     TEXT NOT NULL,             -- 会话上下文 JSON（含当前任务引用）
    state_json  TEXT,                      -- 最近一次任务 State 快照 JSON
    updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 任务状态镜像（与 LangGraph checkpoint 配合，供进度查询与恢复，§7）
CREATE TABLE IF NOT EXISTS task_mirror (
    task_id     TEXT PRIMARY KEY,
    session_id  TEXT NOT NULL,
    status      TEXT NOT NULL,             -- §4.4：PENDING/RUNNING/WAITING_INPUT/DEGRADED/SUCCEEDED/FAILED/CANCELLED/EXPIRED
    current_node TEXT,
    progress    REAL DEFAULT 0,
    missing     TEXT,                      -- 缺失要素 JSON 数组
    state_json  TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ========== 长期记忆（§6.3 职责二：沉淀与复用，§7）==========
CREATE TABLE IF NOT EXISTS user_preferences (
    user_id    TEXT NOT NULL,
    pref_key   TEXT NOT NULL,              -- 如 last_tts_choice / last_bg_ratio / style
    pref_value TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, pref_key)
);

CREATE TABLE IF NOT EXISTS task_history (
    task_id        TEXT PRIMARY KEY,
    user_id        TEXT NOT NULL,
    ppt_name       TEXT,
    tts_choice     TEXT,
    page_count     INTEGER,
    video_url      TEXT,
    cost_estimate  REAL,                   -- 消耗（费用/额度）
    status         TEXT,
    degraded       INTEGER DEFAULT 0,      -- 是否有段落降级兜底（§4.4 DEGRADED 标记）
    error          TEXT,
    created_at     TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS tts_preferences (
    user_id   TEXT NOT NULL,
    provider  TEXT NOT NULL,
    voice     TEXT NOT NULL,
    use_count INTEGER DEFAULT 1,
    PRIMARY KEY (user_id, provider, voice)
);

-- ========== LangGraph checkpoint（框架自动管理，无需手工写入）==========
-- checkpoints / checkpoint_blobs / checkpoint_writes：
-- 由 langgraph-checkpoint-sqlite 自动创建，保存每次图执行的快照与 HITL 挂起数据。
-- 配合 builder.py 的 SqliteSaver，服务重启后以 thread_id（=task_id）续跑（§4.2）。
