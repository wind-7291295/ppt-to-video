# PPT/PPTX 转视频智能 Agent

依据 [docs/design.md](docs/design.md)（v1.1）实现的完整工程：上传 PPT 四要素，自动完成
「要素校验(HITL) → PPT 拆图 → 讲稿生成 → 视频生成(Seedance) → 合片」，输出可下载视频成片。

## 项目结构

```
├── backend/            # FastAPI + LangGraph + Redis/SQLite 记忆 + Provider 可插拔
│   ├── app/
│   │   ├── main.py             # FastAPI 入口
│   │   ├── api/                # upload / tasks(+SSE) / tts / prefs / health
│   │   ├── graph/              # PPT2VideoState + builder + 5 节点
│   │   ├── memory/             # redis_memory / sqlite_store / schema.sql
│   │   ├── providers/          # video(seedance 默认 kling/runway/veo) / tts(edge_tts 默认) / vision
│   │   └── services/           # ppt2pdf / ffmpeg_merge
│   ├── tests/                  # 节点单测 + 图级集成 + API 契约
│   └── Dockerfile
├── frontend/           # Vue 3 + Vite + Element Plus + Pinia（SSE 实时进度）
├── docker-compose.yml
└── docs/design.md      # 设计文档
```

## 快速开始（Docker Compose）

```bash
# 1. 配置密钥（火山方舟 Seedance，附录 B.1；也可先不配，走 Mock 桩跑通流程）
cp .env.example .env    # 填入 ARK_API_KEY

# 2. 一键启动后端 + Redis + 前端
docker compose up -d --build

# 3. 访问
#    前端    http://localhost:8080
#    后端    http://localhost:8000/docs
#    健康检查 http://localhost:8000/api/health
```

## 本地开发（后端）

```bash
cd backend
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
# 宿主依赖：libreoffice、poppler-utils(pdftoppm)、ffmpeg
# 可选依赖：edge-tts 需要联网；Redis 可在无 Redis 时以 SQLite 兜底(redis_url 留空)
export SQLITE_PATH=./memory.db UPLOAD_DIR=./uploads ARTIFACT_DIR=./artifacts
uvicorn app.main:app --reload --port 8000
```

测试（离线可跑，Provider 全部为桩实现）：

```bash
cd backend && python -m pytest tests -v
```

## 任务状态机（§4.4，全局唯一口径）

`PENDING → RUNNING ⇄ WAITING_INPUT → DEGRADED/SUCCEEDED/FAILED/CANCELLED/EXPIRED`

- HITL：要素缺失时图在 `validate_input` 节点 `interrupt()` 挂起，`POST /api/tasks/{id}/resume`
  以 `Command(resume=...)` 恢复（LangGraph checkpoint 落 SQLite，重启可续跑）。
- 降级：视频段重试 ≤3 次仍失败 → 「静态背景图 + 配音 + 字幕」兜底片段，任务成功但标记 `degraded`。

## API 一览（§8.1）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/upload` | 上传文件（ppt/pptx、人物图、背景图） |
| GET | `/api/tts/options` | TTS 音色列表 |
| POST | `/api/tasks` | 创建任务（缺要素返回 400 + missing 清单） |
| GET | `/api/tasks/{id}` | 任务状态/进度/缺失清单 |
| POST | `/api/tasks/{id}/resume` | HITL 补齐恢复 |
| GET | `/api/tasks/{id}/events` | SSE 事件流 |
| GET | `/api/tasks/{id}/video` | 下载成片 |
| POST | `/api/tasks/{id}/cancel` | 取消任务 |
| POST | `/api/tasks/{id}/retry` | 失败任务重建 |
| GET | `/api/health` | 健康检查 |
| GET/DELETE | `/api/me/preferences` | 长期记忆读写 |

设置 `APP_MOCK=1`（或无 ARK_API_KEY）时，视频/TTS/视觉 Provider 自动落入 Mock 桩，
可无密钥端到端跑通全流程。
