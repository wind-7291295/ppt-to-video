"""节点四：video_generation（§5.4 逐段生成 + 降级兜底）。

逐段：组装段落 Prompt（人物图+背景图+讲稿+配音）→ Provider.create_task 异步提交 →
轮询（指数退避 2s→4s→…封顶30s，单段超时 15min）→ 下载段落视频；
失败重试 ≤3 次（指数退避）；仍失败 → 该段降级为「静态背景图+配音」（§10/§5.5），
任务标记 degraded（§4.4 DEGRADED → SUCCEEDED）。
"""
from __future__ import annotations

import time
from typing import Any

from langgraph.types import Command

from ...config import settings
from ...providers import get_registry
from ...services.ffmpeg_merge import build_static_segment
from ..state import NodeName

_SEGMENT_PROMPT_TMPL = (
    "场景：使用提供的背景模型图片作为画面环境；\n"
    "人物：使用提供的人物模型图片作为讲解数字人形象；\n"
    "内容：按讲稿逐句口播，口型与配音同步：{script}\n"
    "配音：使用提供的音频文件作为该段音轨；\n"
    "画面比例：16:9，高清，风格与背景图保持一致。\n"
    "本段为第 {page_no} 页讲解。"
)


def build_segment_prompt(seg: dict, page_no: int) -> str:
    """组装单段生成提示词（§5.4 模板）。"""
    return _SEGMENT_PROMPT_TMPL.format(
        script=(seg.get("script_text") or "")[:200], page_no=page_no
    )


def _generate_one_segment(provider, prompt: str, persona: str, bg: str, audio: str,
                          dest: str) -> str:
    """单段：提交 → 轮询 → 下载。返回本地视频路径；失败抛异常（由调用方重试）。"""
    task_id = provider.create_task(prompt, persona, bg, audio)
    deadline = time.time() + settings.video_timeout_s
    backoff = 2
    while time.time() < deadline:
        result = provider.query_status(task_id)
        if result.status == "success":
            return provider.download_to(task_id, dest)
        if result.status == "failed":
            raise RuntimeError(f"视频段 {task_id} 生成失败: {result.error}")
        # pending / running / 429 等：指数退避（2→4→8…封顶30s，附录 B.3）
        time.sleep(min(backoff, 30))
        backoff *= 2
    raise TimeoutError(f"视频段 {task_id} 轮询超时（>{settings.video_timeout_s}s）")


def video_generation(state: dict[str, Any]) -> Command:
    registry = get_registry()
    provider = registry.get_video()

    task_id = state["task_id"]
    persona = state.get("persona_image") or ""
    bg = state.get("background_image") or ""
    scripts = state.get("scripts") or []
    seg_dir = settings.artifact_root / task_id / "segments"
    seg_dir.mkdir(parents=True, exist_ok=True)

    video_paths: list[str] = []
    degraded_segments: list[int] = []

    for i, seg in enumerate(scripts, start=1):
        prompt = build_segment_prompt(seg, seg.get("page_no", i))
        dest = str(seg_dir / f"seg_{i:03d}.mp4")
        ok = False
        for attempt in range(1, settings.video_retry_max + 1):
            try:
                video_paths.append(_generate_one_segment(
                    provider, prompt, persona, bg, seg.get("tts_audio") or "", dest))
                ok = True
                break
            except Exception as exc:  # noqa: BLE001 - 段落级重试
                print(f"[{NodeName.VIDEO}] 第{i}段第{attempt}/{settings.video_retry_max}次失败: {exc!r}")
                if attempt < settings.video_retry_max:
                    time.sleep(2 ** attempt)  # 指数退避（§10）
        if not ok:
            # 降级：静态背景图 + 配音 + 字幕（§10 / §5.5）
            static_dest = str(seg_dir / f"seg_{i:03d}_fallback.mp4")
            build_static_segment(
                bg or (seg.get("image") or ""),
                seg.get("tts_audio") or "",
                static_dest,
                subtitle=seg.get("script_text") or "",
            )
            video_paths.append(static_dest)
            degraded_segments.append(seg.get("page_no", i))
            print(f"[{NodeName.VIDEO}] 第{i}段已降级为静态兜底片段")

    return Command(
        update={
            "video_paths": video_paths,
            "degraded": bool(degraded_segments),
            "degraded_segments": degraded_segments,
            "error": None,
        }
    )
