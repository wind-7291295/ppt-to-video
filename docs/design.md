# PPT/PPTX 转视频智能 Agent 设计文档

> 版本：v1.1 ｜ 状态：草案 ｜ 更新日期：2026-12-02

**修订记录**

| 版本 | 日期 | 说明 |
| --- | --- | --- |
| v1.0 | 2026-12-02 | 初稿：四要素入参、LangGraph 四节点流程、Redis/SQLite 记忆、Vue 前端 |
| v1.1 | 2026-12-02 | 视频生成定稿 Seedance（火山方舟）；新增附录 B 调用规格；TTS 默认 edge-tts；补全任务状态机/合片节点/API 契约/非功能需求/测试策略 |

**目录**

1. [项目概述](#1-项目概述)
2. [总体架构](#2-总体架构)
3. [技术选型](#3-技术选型)
4. [核心流程编排（LangGraph）](#4-核心流程编排langgraph)
5. [节点详细设计](#5-节点详细设计)
6. [记忆系统设计](#6-记忆系统设计)
7. [数据模型设计（SQLite）](#7-数据模型设计sqlite)
8. [后端服务与 API 设计](#8-后端服务与-api-设计)
9. [前端设计（Vue 3 + HTML）](#9-前端设计vue-3--html)
10. [错误处理与容错](#10-错误处理与容错)
11. [部署方案（Docker Compose）](#11-部署方案docker-compose)
12. [项目目录结构](#12-项目目录结构)
13. [里程碑与扩展规划](#13-里程碑与扩展规划)
14. [非功能需求与可观测性](#14-非功能需求与可观测性)
15. [测试策略](#15-测试策略)

附录 A：[风险与对策](#附录-a风险与对策) ｜ 附录 B：[Seedance 调用规格（火山方舟 / 即梦）](#附录-bseedance-调用规格火山方舟--即梦)

---

## 1. 项目概述

### 1.1 背景与目标

将用户的 PPT/PPTX 演示文稿自动转化为带有数字人讲解的视频成片。用户仅需提供：

- PPT/PPTX 文件（附件）；
- 人物模型图片（数字人形象）；
- 背景模型图片（视频场景背景）；
- 语音 TTS 选择（配音音色）。

系统自动完成「要素校验 → PPT 拆图 → 讲稿生成 → 视频生成」全流程，输出可下载的视频文件，降低视频制作门槛。

### 1.2 核心能力

| 能力 | 说明 |
| --- | --- |
| 要素校验（HITL） | 入参不齐时中断流程，要求用户在界面补齐后再继续 |
| PPT 拆图 | 将 PPT/PPTX 逐页渲染为高清图片（PNG） |
| 讲稿生成 | 优先读取 PPT 备注作为每段讲稿；无备注时由多模态大模型看图生成 |
| 配音合成 | 依据用户选择的 TTS 音色，将讲稿合成为语音 |
| 视频生成 | 将人物图 + 背景图 + 讲稿 + 配音组装成提示词，交 **Seedance**（火山方舟）逐段生成并合并 |

### 1.3 术语表

| 术语 | 含义 |
| --- | --- |
| HITL | Human-in-the-Loop，人在环上，流程中断等待用户输入后恢复 |
| 短期记忆 | 会话/任务级上下文，Redis 承载，SQLite 持久化兜底 |
| 长期记忆 | 用户偏好与历史任务沉淀，SQLite 承载 |
| 讲稿（Script） | 视频某一段的解说词文本，与 PPT 单页一一对应 |
| Provider | 视频生成 / TTS / 视觉大模型的适配器抽象 |
| Checkpoint | LangGraph 图执行的持久化快照（落 SQLite），服务重启后可断点续跑 |
| DEGRADED | 降级完成状态：个别视频段用静态图兜底，整体任务仍算成功 |
| SSE | Server-Sent Events，服务端向前端单向推送实时进度的事件流 |

---

## 2. 总体架构

```mermaid
flowchart TB
    subgraph FE["前端（Vue3 + HTML）"]
        A1[任务创建页<br/>上传四要素]
        A2[HITL 补齐交互<br/>缺失要素表单]
        A3[任务进度/结果页]
        A4[历史任务与偏好回填]
    end

    subgraph BE["后端服务（Python / FastAPI）"]
        B1[API 层<br/>上传/建任务/查询/恢复]
        B2["流程编排引擎<br/>LangGraph <br/>(validate → split → script → video)"]
        B3[记忆服务<br/>Redis 短期 + SQLite 持久化/长期]
        B4[节点执行器]
    end

    subgraph EXT["外部能力"]
        C1[LibreOffice / pdftoppm<br/>PPT 转图片]
        C2[视觉大模型<br/>看图生成讲稿]
        C3[TTS 服务<br/>edge-tts(默认)/Azure/讯飞/火山]
        C4[视频生成大模型<br/>Seedance(默认)/Kling/Runway/Veo]
        C5[ffmpeg<br/>音视频合并]
    end

    FE -->|HTTP/SSE| BE
    B2 --> B4
    B2 <--> B3
    B4 --> C1 & C2 & C3 & C4 & C5

    style FE fill:#eef4ff,stroke:#3366cc
    style BE fill:#f0f7f0,stroke:#2e8b57
    style EXT fill:#fff8e6,stroke:#cc8800
```

### 2.1 分层职责

| 层 | 职责 |
| --- | --- |
| 前端层 | 要素上传、HITL 补齐、进度展示（SSE 实时）、历史查询 |
| API 层 | 文件上传、任务创建、任务查询/恢复、配置拉取 |
| 编排层 | LangGraph 状态机编排四个业务节点，支持中断/恢复/重试 |
| 节点层 | 拆图、讲稿、配音、视频生成的具体执行器，通过 Provider 适配外部模型 |
| 记忆层 | Redis 短期记忆（会话上下文、任务状态、进度），SQLite 负责短期记忆持久化与长期记忆沉淀 |
| 基础设施 | LibreOffice、ffmpeg、对象存储（本地磁盘即可） |

---

## 3. 技术选型

| 组件 | 选型 | 说明 |
| --- | --- | --- |
| 语言 | Python 3.11+ | 生态成熟，模型 SDK 齐全 |
| 流程编排 | LangGraph | 有向图状态机，原生支持 interrupt()/resume 的 HITL 机制与条件边 |
| Web 框架 | FastAPI + Uvicorn | 异步 API + SSE 实时进度 |
| 短期记忆 | Redis 7.x | 会话上下文、任务状态、进度，TTL 自动过期 |
| 记忆持久化 | SQLite 3 | 短期记忆快照落盘（Redis 重启可恢复）+ 长期记忆（偏好、历史） |
| 前端 | Vue 3 + Vite + Element Plus + HTML | SPA，表单/对话框/进度条组件齐全 |
| PPT 解析 | python-pptx | 读取页面、备注（notes_slide）、图片与文本 |
| PPT 转图 | LibreOffice headless + pdftoppm | 保真渲染，逐页输出 PNG |
| TTS | 可插拔 Provider，默认 edge-tts（可切 Azure / 讯飞 / 火山 TTS） | 由入参 tts_choice 选择，见附录 B.6 |
| 视频生成 | **Seedance（字节跳动，即梦 / 火山方舟）**为主选，其余保持可插拔 | 统一异步任务接口，默认 `seedance` |
| 视觉理解 | GPT-4o / Qwen-VL / Gemini 等多模态视觉模型 | 无备注时看图生成讲稿 |
| 音视频处理 | ffmpeg | 音轨合成、分段视频拼接、转码 |
| 部署 | Docker Compose | 一键启动后端 + Redis + 前端 |

---

## 4. 核心流程编排（LangGraph）

### 4.1 状态定义（State）

```python
from typing import TypedDict, Optional
from langgraph.graph import StateGraph

class PPT2VideoState(TypedDict, total=False):
    task_id: str                      # 任务唯一 ID
    # —— 入参（四要素）——
    ppt_path: Optional[str]           # PPT/PPTX 落盘路径
    persona_image: Optional[str]      # 人物模型图片路径
    background_image: Optional[str]   # 背景模型图片路径
    tts_choice: Optional[str]         # TTS 音色标识
    # —— 校验结果 ——
    missing: list[str]                # 缺失要素清单（HITL 依据）
    validated: bool                   # 要素是否齐全
    # —— 中间产物 ——
    page_images: list[str]            # 每页图片路径（与页序一致）
    page_notes: list[Optional[str]]   # 每页备注原文（可能为空）
    scripts: list[dict]               # [{page_no, image, script_text, tts_audio}]
    video_paths: list[str]            # 每段视频路径
    final_video: str                  # 合并后的最终视频
    error: Optional[str]              # 错误信息
    retry_count: dict                 # 各节点重试计数
```

### 4.2 图结构与流转

```mermaid
flowchart LR
    START([START]) --> VALIDATE["1. validate_input<br/>校验四要素"]
    VALIDATE -->|"齐全"| SPLIT["2. split_ppt<br/>逐页拆图"]
    VALIDATE -->|"缺失"| HITL{{"interrupt() 挂起<br/>等待用户在界面补齐"}}
    HITL -->|"resume 恢复"| VALIDATE
    SPLIT --> SCRIPT["3. script_generation<br/>备注优先，无备注则看图生成"]
    SCRIPT --> VIDEO["4. video_generation<br/>组装要素调大模型生成视频"]
    VIDEO --> MERGE["5. merge_audio_video<br/>配音+分段合片"]
    MERGE --> END2([END])
```

```python
import os
from langgraph.graph import StateGraph, START, END
from langgraph.types import interrupt, Command
from langgraph.checkpoint.sqlite import SqliteSaver  # checkpoint 落 SQLite

def validate_input(state: PPT2VideoState) -> Command:
    required = ["ppt_path", "persona_image", "background_image", "tts_choice"]
    missing = [k for k in required if not state.get(k)]
    if missing:
        # HITL：interrupt() 挂起当前线程，将缺失清单抛给前端；
        # 前端补齐后以 Command(resume=补齐数据) 恢复，本函数会带着补齐数据重新执行
        user_fix = interrupt({"event": "input_required", "missing": missing})
        for k in missing:
            state[k] = user_fix[k]
        return Command(update={"missing": [], "validated": True})
    return Command(update={"validated": True})

graph = StateGraph(PPT2VideoState)
graph.add_node("validate_input", validate_input)
graph.add_node("split_ppt", split_ppt)
graph.add_node("script_generation", script_generation)
graph.add_node("video_generation", video_generation)
graph.add_node("merge_audio_video", merge_audio_video)

graph.add_edge(START, "validate_input")
# HITL 挂起/恢复都在 validate_input 节点内部完成，无需条件边
graph.add_edge("validate_input", "split_ppt")
graph.add_edge("split_ppt", "script_generation")
graph.add_edge("script_generation", "video_generation")
graph.add_edge("video_generation", "merge_audio_video")
graph.add_edge("merge_audio_video", END)

# —— 持久化 checkpoint：图执行快照落 SQLite，服务重启后可从断点续跑
checkpointer = SqliteSaver.from_conn_string(os.environ["SQLITE_PATH"])
agent = graph.compile(checkpointer=checkpointer)

# 首次执行：thread_id 以 task_id 命名，保证每任务独立状态线程
config = {"configurable": {"thread_id": state["task_id"]}}
result = agent.invoke(dict(state), config=config)

# HITL 恢复：以同一 thread_id 定位挂起点，resume 补齐数据后从该点继续
result = agent.invoke(Command(resume=user_fix), config=config)
```

### 4.3 HITL（人在环上）机制说明

| 要素 | 设计 |
| --- | --- |
| 触发时机 | `validate_input` 节点发现任一要素缺失 |
| 挂起方式 | LangGraph `interrupt()`，图在该点暂停，状态已持久化 |
| 前端感知 | 任务状态变为 `WAITING_INPUT`，SSE 推送 `input_required` 事件及缺失清单 |
| 补齐方式 | 前端展示针对性表单（上传框 / 下拉选择），用户提交后调用恢复接口 |
| 恢复方式 | `POST /api/tasks/{id}/resume` → 以 `Command(resume=补齐数据)` 继续执行 |
| 超时保护 | 挂起超过 24h 标记为 `EXPIRED` 并清理；期间可随时恢复 |

### 4.4 任务状态机（全局唯一口径）

| 状态 | 含义 | 触发 | 去向 |
| --- | --- | --- | --- |
| `PENDING` | 任务已创建，等待调度 | 创建任务 | `RUNNING` / `FAILED` |
| `RUNNING` | 图执行中 | 调度器启动 | `WAITING_INPUT` / `SUCCEEDED` / `FAILED` / `CANCELLED` |
| `WAITING_INPUT` | HITL 挂起，等待补齐 | `interrupt()` | `RUNNING`（resume）/ `EXPIRED` / `CANCELLED` |
| `DEGRADED` | 有段落降级兜底，任务仍成功 | 段落重试耗尽走降级 | `SUCCEEDED`（携带 degraded 标记） |
| `SUCCEEDED` | 成片生成完成 | 合片节点结束 | — |
| `FAILED` | 不可恢复错误 | 节点抛错 / 重试耗尽 | 可 `retry` 重建任务 |
| `CANCELLED` | 用户主动取消 | 取消接口 | — |
| `EXPIRED` | HITL 挂起超时 | 24h 定时清理 | — |

```mermaid
stateDiagram-v2
    [*] --> PENDING: 创建任务
    PENDING --> RUNNING: 调度启动
    RUNNING --> WAITING_INPUT: 缺要素 interrupt()
    WAITING_INPUT --> RUNNING: resume 补齐
    WAITING_INPUT --> EXPIRED: 24h 未补齐
    RUNNING --> DEGRADED: 段落降级兜底
    DEGRADED --> SUCCEEDED
    RUNNING --> SUCCEEDED: 合片完成
    RUNNING --> FAILED: 不可恢复错误
    RUNNING --> CANCELLED: 用户取消
    WAITING_INPUT --> CANCELLED: 用户取消
    EXPIRED --> [*]
    SUCCEEDED --> [*]
    FAILED --> [*]
    CANCELLED --> [*]
```

> 该状态机是 §7 `task_mirror.status`、§8 API、§10 容错策略与 §9.3 前端 UI 映射的唯一口径，各章保持一致。

---

## 5. 节点详细设计

### 5.1 节点一：validate_input（要素校验 + HITL）

**输入**：任务入参。**输出**：校验结果 / 缺失清单。

```python
REQUIRED_FIELDS = {
    "ppt_path":          "PPT/PPTX 附件",
    "persona_image":     "人物模型图片",
    "background_image":  "背景模型图片",
    "tts_choice":        "语音 TTS 选择",
}
```

处理逻辑：

1. 遍历 `REQUIRED_FIELDS`，检查字段是否非空且文件存在 / 配置有效；
2. 校验 PPT 后缀为 `.ppt` / `.pptx`，图片为常见格式（png/jpg/webp），TTS 标识在已注册 Provider 列表内；
3. 任一缺失 → 记录 `missing` 清单 → `interrupt()` 挂起 → 前端 HITL 补齐 → resume 后复检；
4. 全部通过 → `validated=True`，进入拆图节点。

**异常处理**：上传文件损坏（如 python-pptx 打不开）→ 视为"要素无效"，同样进入 HITL 请用户重新上传。

### 5.2 节点二：split_ppt（逐页拆图）

**职责**：把 PPT/PPTX 每一页渲染为一张 PNG 图片。

实现方案（保真优先）：

```bash
# 1) LibreOffice headless 将 pptx 转为 pdf（保证版式/字体/动画静态帧还原）
libreoffice --headless --convert-to pdf --outdir /tmp/xxx/ input.pptx

# 2) pdftoppm 按页输出高清 PNG（150~200 DPI）
pdftoppm -png -r 180 input.pdf page
# 输出: page-01.png, page-02.png, ...
```

同时用 `python-pptx` 解析元信息：

```python
from pptx import Presentation
prs = Presentation("input.pptx")
for i, slide in enumerate(prs.slides, start=1):
    notes = slide.notes_slide.notes_text_frame.text if slide.has_notes_slide else None
    # 保存 page_notes[i-1] = notes
```

**产出**：

- `page_images`：与页序一致的图片路径数组；
- `page_notes`：每页备注原文（`None` 表示无备注）；
- 空幻灯片（0 页）→ 节点失败并报错（不进入 HITL，属不可恢复错误）。

**边界情况**：`.ppt`（老格式）先用 LibreOffice 统一转 `.pptx` 再走同一管线。

### 5.3 节点三：script_generation（讲稿生成 + TTS 配音）

**职责**：确定每页视频段的讲稿文本，并按所选 TTS 合成语音。

```mermaid
flowchart TB
    S[逐页处理 page i] --> N{该页有备注?}
    N -->|是| T1[直接使用备注原文<br/>轻度清洗：去控制符/压缩空白]
    N -->|否| T2[视觉大模型看图生成<br/>prompt: 页面图片 + 行业/风格上下文]
    T1 --> TTS[TTS 合成配音 tts_audio_i]
    T2 --> TTS
    TTS --> NEXT{还有下一页?}
    NEXT -->|是| S
    NEXT -->|否| DONE[产出 scripts 数组]
```

无备注页的看图生成提示词模板：

```text
你是一名资深课程/产品讲解员。请根据这张 PPT 页面图片，撰写一段
时长约 {预估秒数} 秒的口播讲稿：
1. 只讲页面上的核心信息，不虚构数据；
2. 语言自然口语化，适合语音合成；
3. 输出 ≤ 200 字，直接给讲稿正文，不要任何解释。
```

**配音**：按 `tts_choice` 路由到对应 Provider，输出每段 `tts_audio`（mp3/wav），并记录每段音频时长（供视频生成时估算镜头时长）。

**产出**：`scripts = [{page_no, image, script_text, tts_audio, audio_duration}]`。

### 5.4 节点四：video_generation（生成视频）

**职责**：把确定的四要素组装成提示词，交视频生成大模型（默认字节跳动 **Seedance**，经**即梦 / 火山方舟**异步任务接口调用）逐段生成，最终合片。Seedance 对「人物模型图 / 背景模型图 / 参照配音」支持良好，适合数字人口播视频；其异步任务接口（提交任务 → 轮询状态 → 拉取结果）与下方段落级流水线天然契合。

逐段生成（推荐）而非一次整片生成，原因：

- 现有视频模型单次生成时长有限（通常 5~15s / 段）；
- 段落级失败可局部重试，成本可控；
- 与讲稿段落天然对齐，便于拼接。

```mermaid
flowchart LR
    A[组装段落 Prompt<br/>人物图+背景图+讲稿+配音] --> B[调用视频生成 Provider<br/>创建异步任务]
    B --> C{轮询任务状态}
    C -->|生成中| B
    C -->|成功| D[下载段落视频]
    C -->|失败| E{重试 < 3 次?}
    E -->|是| B
    E -->|否| F[标记该段失败<br/>报错给用户/降级跳过]
    D --> G[全部段落完成后<br/>ffmpeg 合并+音轨合成]
```

段落 Prompt 模板：

```text
场景：使用提供的背景模型图片作为画面环境；
人物：使用提供的人物模型图片作为讲解数字人形象；
内容：按讲稿逐句口播，口型与配音同步；
配音：使用提供的音频文件作为该段音轨；
画面比例：16:9，高清，风格与背景图保持一致。
```

**产出**：每段视频路径列表 `video_paths`；合片移交节点五（§5.5）。

### 5.5 节点五：merge_audio_video（合片与成片输出）

**职责**：将每段视频与对应配音合流、按页序拼接为最终视频，产出可下载成片。

```bash
# 1) 段落视频 + 本段配音混流（降级段用静态图 + 配音合成）
ffmpeg -i seg_i.mp4 -i seg_i.mp3 -c:v copy -c:a aac -shortest out_i.mp4
# 2) 按页序拼接
ffmpeg -f concat -safe 0 -i list.txt -c copy final.mp4
```

处理要点：

- **降级段**：Seedance 重试耗尽（≤3 次仍失败）的段落，以「静态背景图 + 配音 + 字幕」生成兜底片段（`-loop 1 -i bg.jpg` + `drawtext`），任务标记 `degraded` 但继续合片（配合 §4.4 `DEGRADED → SUCCEEDED`）；
- **可选烧录字幕**：将讲稿文本以 ASS 硬字幕合入成片（列入 M3 扩展）；
- **统一转码**：成片统一 H.264 + AAC、1920×1080、码率 ≤ 8Mbps，控制体积与兼容性；
- **结果登记**：产出路径、时长、大小、降级标记写入 `task_history`（§7），供历史查询与成本统计。

**产出**：`final_video` 路径，任务状态置 `SUCCEEDED`，SSE 推送下载链接。

### 5.6 Provider 抽象（可插拔）

```python
class VideoProvider(ABC):
    name: str
    @abstractmethod
    def create_task(self, prompt: str, persona: str, bg: str, audio: str) -> str: ...
    @abstractmethod
    def query_status(self, task_id: str) -> ProviderResult: ...   # pending/running/success/failed

class TTSProvider(ABC):
    name: str
    @abstractmethod
    def synthesize(self, text: str, voice: str) -> bytes: ...
```

- 视频：默认实现 `seedance`（即梦 / 火山方舟 Seedance，含用户角色/风格图参照、配音对齐参数），并预留 `kling`、`runway`、`veo` 等扩展实现统一接口，配置中心按租户/额度路由；
- TTS：`edge_tts`、`azure`、`xfyun`、`openai` 等，`tts_choice` 即 Provider.voice 的别名；
- 新增模型仅需实现接口并注册，流程编排零改动。

---

## 6. 记忆系统设计

### 6.1 记忆分层与职责

```mermaid
flowchart TB
    subgraph SHORT["短期记忆（会话/任务级）"]
        R1["Redis<br/>• session:{sid}:ctx 会话上下文<br/>• task:{tid}:state 任务状态<br/>• task:{tid}:progress 进度<br/>• session:{sid}:recent 最近任务(LRU)"]
    end
    subgraph PERSIST["持久化（SQLite）"]
        S1["session_store 表<br/>短期记忆快照（写穿/定时）"]
        S2["长期记忆<br/>user_preferences / task_history / tts_preferences"]
    end
    R1 -- "变更写穿 + 定时快照" --> S1
    R1 -- "Redis 重启后回放恢复" --> S1
    S2 -- "任务完成后沉淀<br/>偏好/历史回填前端" --> FE["前端自动回填<br/>（如上次用的 TTS）"]

    style SHORT fill:#eef4ff,stroke:#3366cc
    style PERSIST fill:#f0f7f0,stroke:#2e8b57
```

### 6.2 Redis（短期记忆，主读写）

| Key | TTL | 内容 |
| --- | --- | --- |
| `session:{session_id}:ctx` | 7d | 会话上下文：最近任务参数、当前任务 id、用户 id |
| `task:{task_id}:state` | 30d | 任务全量 State（LangGraph checkpoint 之外的可读镜像） |
| `task:{task_id}:progress` | 30d | 进度百分比 + 阶段名 + 最近事件 |
| `session:{session_id}:recent` | 30d | 最近 10 个任务的 zset，用于历史列表 |

### 6.3 SQLite 双职责

**职责一：短期记忆持久化（兜底恢复）**

- Redis 为主，但每次任务状态变更（节点进入/退出、interrupt 挂起、进度更新）写穿到 `session_store`；
- 另每 60s 定时快照会话上下文；
- Redis 故障或重启后，从 `session_store` 回放到 Redis，任务可继续（LangGraph checkpoint 亦落 SQLite，两者配合）。

**职责二：长期记忆（沉淀与复用）**

- 任务完成后：沉淀用户偏好（`user_preferences`）、任务历史（`task_history`）、TTS 使用频次（`tts_preferences`）；
- 下次创建任务时，前端拉取长期记忆自动回填表单（如"您上次使用 Azure 女声晓晓"），减少重复输入；
- 长期记忆无 TTL，永久保存，可被用户主动清除。

### 6.4 记忆读写时序

```mermaid
sequenceDiagram
    participant FE as 前端
    participant API as API 层
    participant LG as LangGraph
    participant R as Redis
    participant S as SQLite

    FE->>API: 创建任务（含已填要素）
    API->>R: 写入 session ctx / 初始化 task state
    API->>LG: 启动图执行
    LG->>R: 每节点更新 progress（写穿）
    R-->>S: 状态变更写穿 session_store
    LG->>LG: interrupt() 挂起（缺要素）
    R-->>S: 挂起快照
    FE->>API: 查询任务 → 收到 WAITING_INPUT + 缺失清单
    FE->>API: resume(补齐数据)
    API->>LG: Command(resume=...)
    LG->>R: 更新状态，继续执行
    Note over LG,S: …… 后续节点均写穿进度 ……
    LG->>S: 任务完成，沉淀长期记忆（偏好/历史）
```

---

## 7. 数据模型设计（SQLite）

```sql
-- ========== 短期记忆持久化 ==========
CREATE TABLE session_store (
    session_id  TEXT PRIMARY KEY,          -- 会话 ID
    context     TEXT NOT NULL,             -- 会话上下文 JSON（含当前任务引用）
    state_json  TEXT,                      -- 最近一次任务 State 快照 JSON
    updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 任务状态镜像（与 LangGraph checkpoint 配合，供进度查询与恢复）
CREATE TABLE task_mirror (
    task_id     TEXT PRIMARY KEY,
    session_id  TEXT NOT NULL,
    status      TEXT NOT NULL,             -- 见 §4.4 状态机：PENDING/RUNNING/WAITING_INPUT/DEGRADED/SUCCEEDED/FAILED/CANCELLED/EXPIRED
    current_node TEXT,
    progress    REAL DEFAULT 0,
    missing     TEXT,                      -- 缺失要素 JSON 数组
    state_json  TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

-- ========== 长期记忆 ==========
CREATE TABLE user_preferences (
    user_id    TEXT NOT NULL,              -- 用户标识
    pref_key   TEXT NOT NULL,              -- 如 last_tts_choice / last_bg_ratio / style
    pref_value TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, pref_key)
);

CREATE TABLE task_history (
    task_id        TEXT PRIMARY KEY,
    user_id        TEXT NOT NULL,
    ppt_name       TEXT,
    tts_choice     TEXT,
    page_count     INTEGER,
    video_url      TEXT,
    cost_estimate  REAL,                   -- 消耗（费用/额度）
    status         TEXT,
    created_at     TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE tts_preferences (
    user_id   TEXT NOT NULL,
    provider  TEXT NOT NULL,
    voice     TEXT NOT NULL,
    use_count INTEGER DEFAULT 1,
    PRIMARY KEY (user_id, provider, voice)
);

-- ========== LangGraph checkpoint（框架自动管理，无需手工写入） ==========
-- checkpoints / checkpoint_blobs / checkpoint_writes：
-- 由 langgraph-checkpoint-sqlite 自动创建，保存每次图执行的快照与 HITL 挂起数据。
-- 配合 §4.2 的 SqliteSaver，服务重启后以 thread_id（=task_id）续跑。
```

---

## 8. 后端服务与 API 设计

### 8.1 接口清单

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/upload` | 上传文件（ppt/pptx、人物图、背景图），返回落盘路径与类型 |
| GET | `/api/tts/options` | 可选 TTS 列表（provider+voice+试听 url），供前端下拉 |
| POST | `/api/tasks` | 创建任务（四要素引用）；实时校验，缺失要素即返回 `400 + missing 清单` 引导补齐，齐全则建任务返回 `PENDING` |
| GET | `/api/tasks/{task_id}` | 查询任务状态、进度、缺失清单、结果 URL |
| POST | `/api/tasks/{task_id}/resume` | HITL 恢复：提交补齐的要素，resume 图继续执行 |
| GET | `/api/tasks/{task_id}/events` | SSE 实时事件流（进度/阶段/等待输入/完成/失败） |
| GET | `/api/tasks/{task_id}/video` | 下载最终视频（或对象存储直链） |
| POST | `/api/tasks/{task_id}/cancel` | 取消任务，清理中间产物与 Redis key（对应状态 `CANCELLED`，见 §4.4） |
| POST | `/api/tasks/{task_id}/retry` | 失败任务重建并重跑（`FAILED` → `PENDING`） |
| GET | `/api/health` | 健康检查（进程、Redis、SQLite 连通性探活） |
| GET | `/api/me/preferences` | 读取长期记忆，回填前端表单 |
| DELETE | `/api/me/preferences` | 用户主动清除长期记忆 |

### 8.2 创建任务示例

```jsonc
// POST /api/tasks
{
  "session_id": "s_8f3a2",
  "ppt_path": "/data/upload/abc.pptx",
  "persona_image": "/data/upload/persona_1.png",
  "background_image": "/data/upload/bg_2.jpg",
  "tts_choice": "azure:zh-CN-XiaoxiaoNeural"
}
// 响应（缺要素时）—— 400，前端据此弹出 HITL 补齐表单：
// 400 {code: "MISSING_INPUT",
//      missing: ["background_image", "tts_choice"]}
// 响应（要素齐全）—— 200，任务进入调度队列：
// 200 {task_id, status: "PENDING"}
// 注：补齐后再次提交仍校验，直到四要素齐全为止（与 §4.3 复检逻辑一致）
```

### 8.3 SSE 事件规范

```
event: progress    data: {"node":"script_generation","progress":0.55}
event: waiting_input data: {"missing":["background_image","tts_choice"]}
event: success     data: {"video_url":"/api/tasks/t_1/video"}
event: failed      data: {"error":"video provider quota exceeded","node":"video_generation"}
```

### 8.4 统一响应结构与鉴权

**统一响应体**（REST 接口）：

```jsonc
{
  "code": "OK",              // 业务码：OK / MISSING_INPUT / NOT_FOUND / PROVIDER_ERROR / FORBIDDEN ...
  "message": "操作成功",      // 面向用户的文案
  "data": { /* 业务数据 */ }
}
```

**鉴权与会话隔离**：

- 请求携带 `Authorization: Bearer <用户 token>` 或 `X-Session-Id` 标识用户/会话；
- 上传文件落用户独立目录（如 `/data/{user_id}/tasks/{task_id}/...`），任务与产物仅创建者可见；
- 短期记忆 key 带 `session_id` 前缀（§6.2），长期记忆按 `user_id` 读写（§7 主键已按 user_id 设计）；
- 后端统一校验资源归属，防止越权访问他人任务/产物；SSE 通道同样需鉴权。

---

## 9. 前端设计（Vue 3 + HTML）

### 9.1 页面结构

```
前端（Vue 3 + Vite + Element Plus）
├── 任务创建页（首页）
│   ├── 四要素上传区（拖拽上传 PPT/图片，TTS 下拉+试听）
│   ├── 长期记忆回填提示（"上次使用 Azure 晓晓，是否沿用？"）
│   └── 创建按钮 → 跳转进度页
├── HITL 补齐对话框（全局组件）
│   ├── 由 SSE waiting_input 事件触发
│   └── 仅展示缺失要素的表单（补齐后调 resume）
├── 任务进度页
│   ├── 阶段步骤条（校验→拆图→讲稿→视频→合片）
│   ├── 实时进度条 + SSE 事件日志
│   └── 完成：视频播放器 + 下载按钮（失败：错误提示+重试）
└── 历史任务页
    ├── 列表（来自 task_history 长期记忆）
    └── 点击查看详情 / 一键复用参数重建任务
```

### 9.2 关键交互时序（HITL 补齐）

```mermaid
sequenceDiagram
    participant U as 用户
    participant FE as Vue 前端
    participant API as 后端
    participant LG as LangGraph
    U->>FE: 只填了 PPT 就点"生成视频"
    FE->>API: POST /api/tasks
    API->>LG: 启动 → validate_input 发现缺 3 项
    LG->>LG: interrupt() 挂起
    API-->>FE: SSE waiting_input {missing:[...]}
    FE->>U: 弹出补齐对话框（只显示缺失项）
    U->>FE: 上传人物图/背景图，选 TTS
    FE->>API: POST resume
    API->>LG: Command(resume=补齐数据)
    LG->>LG: 复检通过 → 继续拆图
    API-->>FE: SSE progress 一路推送至 success
```

### 9.3 前端技术要点

- Vue 3 `<script setup>` + Pinia 管理任务状态；原生 HTML/CSS 做布局兜底，Element Plus 提供表单/步骤条/上传组件；
- SSE 用 `EventSource` 监听任务事件，断线自动重连（`Last-Event-ID` 续传）；
- 上传走分片/直传后端，限制 pptx ≤ 200MB、图片 ≤ 20MB；
- 页面刷新后通过 `GET /api/tasks/{id}` 恢复进度展示，不丢失；
- 任务状态 → UI 映射（与 §4.4 状态机严格一致）：`PENDING/RUNNING` → 进度条 + 步骤条；`WAITING_INPUT` → HITL 补齐对话框；`DEGRADED` → 播放器 + 下载，并提示"部分片段使用静态兜底"；`SUCCEEDED` → 播放器 + 下载；`FAILED` → 错误详情 + 重试按钮；`CANCELLED/EXPIRED` → 结果页状态说明。

---

## 10. 错误处理与容错

| 场景 | 策略 |
| --- | --- |
| 要素缺失 / 文件无效 | HITL：interrupt 挂起，前端补齐后 resume（可重复多轮） |
| PPT 为空 / 损坏不可恢复 | 节点抛错 → 任务 FAILED，返回明确文案，不进入 HITL |
| 视频 Provider 生成失败 | 单段重试 3 次（指数退避）；仍失败 → 该段降级为「静态背景图 + 配音 + 字幕」兜底，任务成功但标记 degraded |
| TTS 失败 | 换备选音色自动重试 1 次，仍失败则报错可重试该节点 |
| Redis 抖动/重启 | SQLite 快照回放；写穿异步化，失败重试队列 |
| 长任务中断（服务重启） | LangGraph checkpoint 落 SQLite，重启后从最近 checkpoint 继续 |
| 并发额度不足 | Provider 层限流 + 排队，前端展示预计等待时间 |
| 用户取消 | 提供取消接口，清理中间产物与 Redis key |

---

## 11. 部署方案（Docker Compose）

```yaml
services:
  backend:
    build: ./backend
    environment:
      - REDIS_URL=redis://redis:6379/0
      - SQLITE_PATH=/data/memory.db
      - LIBREOFFICE_BIN=libreoffice
      - VIDEO_PROVIDER=seedance   # 默认 Seedance（即梦/火山方舟），可配置
      - TTS_PROVIDER=edge_tts
    volumes:
      - ./data:/data                # 上传文件 + SQLite + 产物
    ports: ["8000:8000"]

  redis:
    image: redis:7-alpine
    command: redis-server --appendonly yes
    volumes:
      - redis_data:/data

  frontend:
    build: ./frontend              # Nginx 托管 Vue 构建产物，反代 /api
    ports: ["8080:80"]
    depends_on: [backend]
```

宿主依赖：`libreoffice`、`poppler-utils`、`ffmpeg`（也可内置到 backend 镜像）。

---

## 12. 项目目录结构

```
ppt-to-video-agent/
├── backend/
│   ├── app/
│   │   ├── main.py               # FastAPI 入口
│   │   ├── api/                  # 路由：tasks / upload / tts / prefs
│   │   ├── graph/
│   │   │   ├── state.py          # PPT2VideoState
│   │   │   ├── builder.py        # LangGraph 构图 + SqliteSaver 编译（thread_id=task_id）
│   │   │   └── nodes/
│   │   │       ├── validate_input.py
│   │   │       ├── split_ppt.py
│   │   │       ├── script_generation.py
│   │   │       └── video_generation.py
│   │   ├── memory/
│   │   │   ├── redis_memory.py   # 短期记忆读写
│   │   │   ├── sqlite_store.py   # 持久化/长期记忆
│   │   │   └── schema.sql
│   │   ├── providers/
│   │   │   ├── video/            # seedance.py(默认) kling.py runway.py veo.py
│   │   │   ├── tts/              # edge_tts.py azure.py xfyun.py
│   │   │   └── vision/           # 视觉大模型讲稿生成
│   │   └── services/             # ppt2pdf / ffmpeg merge
│   ├── tests/                    # 节点单测 + 整图集成测试
│   └── Dockerfile
├── frontend/
│   ├── src/
│   │   ├── App.vue
│   │   ├── views/                # Create / Progress / History
│   │   ├── components/           # HitlDialog.vue / StepBar.vue / UploadZone.vue
│   │   ├── api/                  # axios + SSE（EventSource）
│   │   └── router/               # vue-router 路由表（create / progress / history）
│   └── Dockerfile
├── docker-compose.yml
└── docs/
    └── design.md                 # 本文档
```

---

## 13. 里程碑与扩展规划

### 13.1 里程碑

| 阶段 | 内容 |
| --- | --- |
| M1（MVP） | 四要素上传 + HITL 补齐 + PPT 拆图 + 备注讲稿 + edge-tts 配音 + 段落合片 |
| M2 | 无备注看图生成讲稿（接入视觉大模型）＋ **Seedance** 视频生成接入（异步任务提交/轮询/拉取） |
| M3 | SSE 实时进度 + 长期记忆回填 + 历史任务 + 错误降级 |

### 13.2 扩展方向

- 字幕烧录（ASS 硬字幕）、多语言讲稿翻译；
- 批量任务（多个 PPT 排队），任务优先级；
- 讲稿人工编辑工作台（HITL 扩展到讲稿确认环节）；
- 用户额度/计费体系、模型成本统计；
- 视频风格模板（课程/发布会/口播）一键套用；
- 记忆可解释化：长期记忆管理页面（查看/删除偏好条目）。

---

## 14. 非功能需求与可观测性

| 维度 | 要求 |
| --- | --- |
| 性能 | 单任务目标：拆图 < 30s（50 页内）；讲稿生成 ≤ 60s/页；视频生成受 Seedance 排队影响，以页级进度百分比呈现 |
| 并发 | Provider 层限流 + 排队（每用户/每账号配额）；后端无状态可横向扩容，Redis/SQLite 为共享存储 |
| 安全 | 素材与成片仅创建者可见；上传文件做类型/大小/内容校验；密钥仅存后端环境变量（附录 B.1）；SSE 需鉴权 |
| 可观测性 | 结构化日志（`task_id` 贯穿全链路）；OpenTelemetry 链路追踪（API → 图节点 → Provider）；指标：任务成功率、节点耗时、Provider 失败率、HITL 补齐率 |
| 审计 | `task_history` 记录每次任务的入参摘要、成本、结果与异常，可完整回溯 |

## 15. 测试策略

| 层级 | 内容 |
| --- | --- |
| 单元测试 | 节点纯函数（校验逻辑、讲稿清洗、Prompt 组装、合片命令生成）；Provider 以桩实现 |
| 图级测试 | 用 FakeProvider 跑完整 LangGraph：正常流、HITL 挂起 → resume、失败重试 → 降级、取消 |
| 集成测试 | 真实拆分含备注/无备注各一页的小段 pptx → 生成讲稿 → 合片成功 |
| HITL 模拟 | 模拟 `interrupt()` 挂起后注入补齐数据，断言从挂起点续跑且状态正确 |
| API 测试 | 接口契约测试（含 400 `MISSING_INPUT` 场景）、SSE 事件顺序、鉴权与隔离 |
| 回归基线 | 记录 Seedance 段生成样本（分辨率/时长/失败率）作为质量回归依据 |

---

## 附录 A：风险与对策

| 风险 | 对策 |
| --- | --- |
| Seedance 生成偶发失败/质量不稳 | 段落级重试 + 静态图兜底降级；Prompt 模板沉淀最佳实践；依赖其异步任务接口轮询（pending/running/failed）并处理超时 |
| 字体缺失导致 PPT 渲染失真 | 容器内置常用中文字体（思源黑体等），渲染 DPI ≥ 150 |
| 长 PPT（>30 页）成本高 | 分页预估成本并前置提示，用户可勾选子页范围 |
| HITL 挂起任务堆积 | 24h 过期清理 + 主动取消接口 |
| 多用户 Session/Redis 数据隔离 | key 前缀加入 session_id，SQLite 按 user_id 隔离（见 §8.4） |

---

## 附录 B：Seedance 调用规格（火山方舟 / 即梦）

> 本附录基于火山引擎方舟（Volcengine Ark）视频生成任务接口的公开规范整理，字段、域名与能力以**官方最新 API 文档**为准。Endpoint 形如 `https://ark.cn-beijing.volces.com/api/v3/...`，地域可在火山引擎控制台确认。

### B.1 鉴权

| 项 | 说明 |
| --- | --- |
| 密钥 | 火山引擎控制台 → 方舟/即梦 → API Key 管理，获取 `ARK_API_KEY` |
| 请求头 | `Authorization: Bearer <ARK_API_KEY>`，`Content-Type: application/json` |
| 存放 | 后端环境变量 / 密钥管理服务；**严禁**写入前端与代码仓库 |
| 配额 | 按账号/账单维度限流，超额返回 `429`，需做退避与排队 |

### B.2 创建生成任务（异步提交）

```http
POST /api/v3/contents/generations/tasks
Authorization: Bearer <ARK_API_KEY>
Content-Type: application/json
```

```jsonc
{
  "model": "seedance-1-5-pro",              // 模型标识，以官方可用列表为准
  "content": [
    { "type": "text", "text": "人物按参考图口播讲解，背景使用场景参考图，16:9，电影级光影，动作自然连贯，口型与配音同步。" },
    { "type": "image_url", "image_url": { "url": "https://.../persona.png" } },   // 人物模型图（元素/首帧参照）
    { "type": "image_url", "image_url": { "url": "https://.../bg.jpg" } },        // 背景模型图（场景样式参照）
    { "type": "audio_url", "audio_url": { "url": "https://.../seg_1.mp3" } }    // 可选：参考音频（音色/口型驱动）
  ],
  "parameters": {
    "size": "1920x1080",
    "fps": 24,
    "duration": 8,                          // 单段时长（秒），越短越稳、便于重试
    "watermark": true,
    "negative_prompt": "文字闪烁、画面抖动、肢体畸变"
  }
}
```

**content 多模态字段说明**

| 字段 | 用途 |
| --- | --- |
| `text` | 生成提示词：交代人物动作、口播内容、画面风格 |
| `image_url`（第 1 张） | 人物模型图：作为数字人形象/首帧参照 |
| `image_url`（第 2 张） | 背景模型图：作为场景与画面风格参照 |
| `audio_url`（可选） | 参考音频，用于音色对齐/口型驱动；是否支持随模型能力而定 |

**两个层面的配音**（务必区分）：

1. **主线方案**：旁白由本系统 TTS（附录 B.6）生成独立音轨，Seedance 仅产视频画面，之后由 ffmpeg 将画面与该页配音合流（见 §5.5「合片」）；
2. **可选增强**：Seedance 支持传入参考音频进行音色/口型对齐，可作为提升口播真实感的进阶用法，落地时按官方 `model_capability` 决定是否启用。

**响应（202）**：

```jsonc
{
  "id": "cgt-xxxxx",                        // 任务 id，供轮询
  "model": "seedance-1-5-pro",
  "status": "queued",
  "usage": { "total_tokens": 0, "price_progress": { /* 计费进度 */ } }
}
```

### B.3 轮询协议与状态机

```http
GET /api/v3/contents/generations/tasks/{id}
Authorization: Bearer <ARK_API_KEY>
```

```mermaid
stateDiagram-v2
    [*] --> queued: 创建任务
    queued --> running: 开始生成
    running --> success: 完成，返回 video_url
    running --> failed: 生成失败（可重试）
    running --> cancelled: 用户取消
    failed --> running: 段落级重试（≤3 次）
    success --> [*]
```

**成功响应**：

```jsonc
{
  "id": "cgt-xxxxx",
  "status": "success",
  "content": [
    { "type": "video_url", "video_url": { "url": "https://.../seg_1.mp4" } }
  ],
  "error": null
}
```

**轮询策略**：间隔指数退避（`2s → 4s → 8s → … 封顶 30s`）；单段超时上限（建议 15 min）触发段落重试节点，不无限等待。

### B.4 错误码与重试策略

| 响应码 | 场景 | 处理 |
| --- | --- | --- |
| `401` / `403` | 鉴权失败 / 无权限 | 不重试，提示核对 `ARK_API_KEY` 与账号配额 |
| `400` | 参数错误（size 不支持、模型不可用等） | 修正参数后重试 |
| `429` | 限流 | 指数退避 + 队列化（Provider 层排队） |
| `5xx` | 服务端异常 | 段落重试 3 次，仍失败走「静态背景图 + 配音 + 字幕」降级（见 §10） |
| 任务 `failed` | 生成失败 | 段落级重试 ≤3 次，再失败降级 |

### B.5 Python 调用骨架（httpx，封装进 seedance.py）

```python
import os, time
import httpx

ARK_URL = os.environ.get("ARK_URL", "https://ark.cn-beijing.volces.com/api/v3")
KEY = os.environ["ARK_API_KEY"]

def _headers():
    return {"Authorization": f"Bearer {KEY}"}

def create_task(payload: dict) -> str:
    """提交单段生成任务，返回任务 id。"""
    r = httpx.post(f"{ARK_URL}/contents/generations/tasks",
                   headers=_headers(), json=payload, timeout=60)
    r.raise_for_status()
    return r.json()["id"]

def wait_task(task_id: str, timeout_s: int = 15 * 60) -> dict:
    """轮询直至 success/failed，或超时抛 TimeoutError。"""
    deadline = time.time() + timeout_s
    backoff = 2
    while time.time() < deadline:
        r = httpx.get(f"{ARK_URL}/contents/generations/tasks/{task_id}",
                      headers=_headers(), timeout=30)
        r.raise_for_status()
        data = r.json()
        if data["status"] in ("success", "failed"):
            return data
        time.sleep(min(backoff, 30))
        backoff *= 2
    raise TimeoutError(f"seedance task {task_id} timeout")
```

### B.6 TTS 厂商策略

- **默认**：`edge-tts`（免费、本地可跑、中文发音自然，适合 MVP）；
- **可选**：火山引擎 TTS（与 Seedance 同生态）、Azure TTS、讯飞——保持 `tts_preferences` 可插拔；
- `tts_choice` 采用 `provider:voice` 别名（如 `edge_tts:zh-CN-XiaoxiaoNeural`），前端下拉数据来自 `GET /api/tts/options`，并建议提供音色「试听」接口；
- 长期记忆记录用户最近使用的音色，下次任务自动回填（见 §7 `tts_preferences`）。

---

*本文档为设计草案，接口与数据结构在实现阶段可能微调。*
