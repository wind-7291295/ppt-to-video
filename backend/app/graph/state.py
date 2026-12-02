"""Graph 状态（§4.1）与全局状态机（§4.4）常量。"""
from __future__ import annotations

from typing import Any, Optional, TypedDict


class PPT2VideoState(TypedDict, total=False):
    # —— 元信息 ——
    task_id: str                      # 任务唯一 ID
    session_id: str                   # 会话 ID（隔离与最近任务）
    user_id: str                      # 用户标识（长期记忆 / 历史）
    # —— 入参（四要素）——
    ppt_path: Optional[str]           # PPT/PPTX 落盘路径
    persona_image: Optional[str]      # 人物模型图片路径
    background_image: Optional[str]   # 背景模型图片路径
    tts_choice: Optional[str]         # TTS 音色标识（provider:voice）
    # —— 校验结果 ——
    missing: list[str]                # 缺失要素清单（HITL 依据）
    validated: bool                   # 要素是否齐全
    # —— 中间产物 ——
    page_images: list[str]            # 每页图片路径（与页序一致）
    page_notes: list[Optional[str]]   # 每页备注原文（可能为空 / 空串）
    scripts: list[dict]               # [{page_no, image, script_text, tts_audio, audio_duration}]
    video_paths: list[str]            # 每段视频路径（含降级兜底片段）
    degraded: bool                    # 是否有段落降级兜底（§4.4 DEGRADED）
    degraded_segments: list[int]      # 降级段页码
    final_video: str                  # 合并后的最终视频
    error: Optional[str]              # 错误信息
    retry_count: dict                 # 各节点重试计数


# ========== 任务状态机（§4.4，全局唯一口径）==========
class TaskStatus:
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    WAITING_INPUT = "WAITING_INPUT"
    DEGRADED = "DEGRADED"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


# ========== 图节点与阶段进度（供 SSE 进度条 / 步骤条）==========
class NodeName:
    VALIDATE = "validate_input"
    SPLIT = "split_ppt"
    SCRIPT = "script_generation"
    VIDEO = "video_generation"
    MERGE = "merge_audio_video"


NODE_PROGRESS: dict[str, float] = {
    NodeName.VALIDATE: 0.05,
    NodeName.SPLIT: 0.30,
    NodeName.SCRIPT: 0.60,
    NodeName.VIDEO: 0.90,
    NodeName.MERGE: 1.00,
}

# 步骤条顺序（前端 StepBar 同样维护，这里供后端语义校验）
NODE_ORDER: list[str] = [
    NodeName.VALIDATE,
    NodeName.SPLIT,
    NodeName.SCRIPT,
    NodeName.VIDEO,
    NodeName.MERGE,
]


def empty_state(task_id: str, session_id: str, user_id: str) -> dict[str, Any]:
    return {
        "task_id": task_id,
        "session_id": session_id,
        "user_id": user_id,
        "missing": [],
        "validated": False,
        "page_images": [],
        "page_notes": [],
        "scripts": [],
        "video_paths": [],
        "degraded": False,
        "degraded_segments": [],
        "final_video": "",
        "error": None,
        "retry_count": {},
    }
