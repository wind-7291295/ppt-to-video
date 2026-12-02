"""节点五：merge_audio_video（§5.5 合片与成片输出）。

1) 段落视频 + 本段配音混流（降级段已含音轨，mux 幂等无害）；
2) 按页序拼接，统一转码 H.264 + AAC / 1920x1080 / ≤8Mbps；
3) 产出 final_video 路径（任务历史登记由 builder 收尾完成，§5.5 结果登记）。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from langgraph.types import Command

from ...config import settings
from ...services.ffmpeg_merge import concat_videos, mux_audio_video, probe_duration, probe_size


def merge_audio_video(state: dict[str, Any]) -> Command:
    task_id = state["task_id"]
    video_paths = state.get("video_paths") or []
    scripts = state.get("scripts") or []

    if not video_paths:
        raise RuntimeError("合片失败：无任何段落视频（超出预期，见错误处理 §10）")

    merged_dir = settings.artifact_root / task_id / "merged"
    merged_dir.mkdir(parents=True, exist_ok=True)
    final_path = settings.artifact_root / task_id / f"final_{task_id}.mp4"

    muxed: list[str] = []
    for i, video in enumerate(video_paths, start=1):
        audio = scripts[i - 1].get("tts_audio") if i - 1 < len(scripts) else None
        out = str(merged_dir / f"mux_{i:03d}.mp4")
        muxed.append(mux_audio_video(video, audio, out))

    final = concat_videos(muxed, str(final_path))

    # 产物信息（§5.5 结果登记需要，随状态返回）
    return Command(
        update={
            "final_video": final,
            "final_size": probe_size(final),
            "final_duration": probe_duration(final),
            "error": None,
        }
    )
