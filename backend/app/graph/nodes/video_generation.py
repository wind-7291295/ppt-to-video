"""节点四：video_generation（§5.4 逐段生成 + 降级兜底）。

逐段：组装画中画口播 Prompt（人物图 + 幻灯片页图 + 讲稿 + 本段配音）→
Provider.create_task 异步提交（段时长按配音 audio_duration 自适应）→
轮询（指数退避 2s→4s→…封顶30s，单段超时 15min）→ 下载段落视频；
失败重试 ≤3 次（指数退避）；仍失败 → 该段降级为「静态背景图+配音」（§10/§5.5），
任务标记 degraded（§4.4 DEGRADED → SUCCEEDED）。
"""
from __future__ import annotations

import math
import time
from typing import Any

from langgraph.types import Command

from ...config import settings
from ...providers import get_registry
from ...providers.video.base import ProviderFatalError
from ...services.ffmpeg_merge import build_static_segment
from ..state import NodeName

_SEGMENT_PROMPT_TMPL = (
    "场景：以参考的幻灯片页面截图作为主画面背景，保持页面排版与配色不变；\n"
    "人物：参考人物模型图片中的讲解者，以画中画形式出现在画面右侧（侧边），形象与参考图保持一致；\n"
    "口播：人物面向镜头自然讲解，口型与参考音频严格同步，语气平稳；\n"
    "讲稿：{script}\n"
    "要求：不要生成额外人声、旁白或背景音乐；16:9 高清，画面稳定，无抖动、无肢体畸变。\n"
    "本段为第 {page_no} 页讲解。"
)


def build_segment_prompt(seg: dict, page_no: int) -> str:
    """组装单段生成提示词（§5.4 模板）。"""
    return _SEGMENT_PROMPT_TMPL.format(
        script=(seg.get("script_text") or "")[:200], page_no=page_no
    )


def _target_duration(seg: dict) -> float:
    """段目标时长：优先取本段配音实测时长 + 0.5s 缓冲；无配音时长时用兜底默认值。"""
    audio_duration = seg.get("audio_duration") or 0.0
    if audio_duration > 0:
        return math.ceil(audio_duration + 0.5)
    return float(settings.video_duration or 8)


def _generate_one_segment(provider, prompt: str, persona: str, bg: str, audio: str,
                          dest: str, duration: float) -> str:
    """单段：提交 → 轮询 → 下载。返回本地视频路径；失败抛异常（由调用方重试）。"""
    task_id = provider.create_task(prompt, persona, bg, audio, duration=duration)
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
    default_bg = state.get("background_image") or ""
    scripts = state.get("scripts") or []
    seg_dir = settings.artifact_root / task_id / "segments"
    seg_dir.mkdir(parents=True, exist_ok=True)

    video_paths: list[str] = []
    degraded_segments: list[int] = []

    for i, seg in enumerate(scripts, start=1):
        prompt = build_segment_prompt(seg, seg.get("page_no", i))
        # 背景优先用该页幻灯片截图，缺省时回退到上传的背景模型图
        bg = seg.get("image") or default_bg
        audio = seg.get("tts_audio") or ""
        duration = _target_duration(seg)
        dest = str(seg_dir / f"seg_{i:03d}.mp4")
        ok = False
        for attempt in range(1, settings.video_retry_max + 1):
            try:
                video_paths.append(_generate_one_segment(
                    provider, prompt, persona, bg, audio, dest, duration))
                ok = True
                break
            except Exception as exc:  # noqa: BLE001 - 段落级重试
                print(f"[{NodeName.VIDEO}] 第{i}段第{attempt}/{settings.video_retry_max}次失败: {exc!r}")
                # 致命错误（鉴权/模型未开通/不存在）不做退避重试，直接进入本段降级
                if isinstance(exc, ProviderFatalError):
                    break
                if attempt < settings.video_retry_max:
                    time.sleep(2 ** attempt)  # 指数退避（§10）
        if not ok:
            # 降级：静态背景图 + 配音 + 字幕（§10 / §5.5）
            static_dest = str(seg_dir / f"seg_{i:03d}_fallback.mp4")
            build_static_segment(
                bg,
                audio,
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
