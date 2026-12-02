"""节点三：script_generation（§5.3 讲稿生成 + TTS 配音）。

逐页：备注优先（轻度清洗）→ 无备注走视觉大模型看图生成（§5.3 提示词模板）→
按句读把讲稿拆成不超过字符预算的片段（单段配音 ≤ 模型 15s 上限）→
TTS 按 `provider:voice` 逐片合成 → 记录音频时长（供视频镜头时长自适应）。
TTS 失败：换备选音色自动重试 1 次（§10），仍失败抛错（节点级可重试）。
"""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

from langgraph.types import Command

from ...config import settings
from ...providers import get_registry
from ...services.ffmpeg_merge import probe_duration
from ..state import NodeName

_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_WS_RE = re.compile(r"\s+")
_SENT_RE = re.compile(r"(?<=[。！？!?；;，,、])")


def clean_script(text: str) -> str:
    """轻度清洗：去控制符 + 压缩空白（§5.3 T1 分支）。"""
    return _WS_RE.sub(" ", _CTRL_RE.sub("", text)).strip()


def split_script_chunks(text: str, max_chars: int) -> list[str]:
    """按句读（句末/停顿标点）把讲稿切成不超过字符预算的片段。

    无标点长句兜底按字符硬切；返回的每片都可独立合成一段配音。
    """
    text = clean_script(text)
    if not text:
        return []
    parts = [p for p in _SENT_RE.split(text) if p and p.strip()]
    chunks: list[str] = []
    cur = ""
    for part in parts:
        if cur and len(cur) + len(part) > max_chars:
            chunks.append(cur.strip())
            cur = part
        else:
            cur += part
    if cur.strip():
        chunks.append(cur.strip())

    out: list[str] = []
    for chunk in chunks:
        if len(chunk) <= max_chars:
            out.append(chunk)
            continue
        for k in range(0, len(chunk), max_chars):
            piece = chunk[k:k + max_chars].strip()
            if piece:
                out.append(piece)
    return [c for c in out if c]


def estimate_seconds(text: str) -> int:
    """按字数估算口播时长（约 4 字/秒 + 缓冲）。"""
    return max(5, min(60, len(text) // 4 + 3))


def build_script_prompt(image_path: str, hint: dict) -> str:
    """无备注页的看图生成提示词（§5.3 模板原文）。"""
    return (
        "你是一名资深课程/产品讲解员。请根据这张 PPT 页面图片，撰写一段"
        f"时长约 {hint.get('estimated_seconds', 20)} 秒的口播讲稿：\n"
        "1. 只讲页面上的核心信息，不虚构数据；\n"
        "2. 语言自然口语化，适合语音合成；\n"
        "3. 输出 ≤ 200 字，直接给讲稿正文，不要任何解释。"
    )


def _synthesize_with_retry(tts, voice: str, text: str) -> bytes:
    """TTS 合成，首失败换备选音色重试 1 次（§10）。"""
    voices = [v.voice for v in tts.voices()]
    candidates = [voice] + [v for v in voices if v != voice][:1]
    last_err: Exception | None = None
    for attempt, cand in enumerate(candidates):
        try:
            return tts.synthesize(text, cand)
        except Exception as exc:  # noqa: BLE001 - 换音色重试
            last_err = exc
            if attempt == 0 and len(candidates) > 0:
                print(f"[script_generation] TTS({cand}) 失败，尝试备选音色重试: {exc!r}")
                continue
    raise RuntimeError(f"TTS 合成失败（已重试备选音色）：{last_err}")


def script_generation(state: dict[str, Any]) -> Command:
    registry = get_registry()
    provider_name, voice = registry.resolve_voice(state["tts_choice"])
    tts = registry.get_tts(provider_name)
    vision = registry.get_vision()

    task_id = state["task_id"]
    page_images = state.get("page_images") or []
    page_notes = state.get("page_notes") or []
    audio_dir = settings.artifact_root / task_id / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    scripts: list[dict] = []
    t0 = time.time()
    total_chunks = 0
    for i, image in enumerate(page_images, start=1):
        note = page_notes[i - 1] if i - 1 < len(page_notes) else None
        if note and note.strip():
            script_text = clean_script(note)
            source = "note"
        else:
            hint = {"page_no": i, "estimated_seconds": estimate_seconds("") + 10}
            script_text = clean_script(vision.script_from_image(image, hint))
            source = "vision"

        chunks = split_script_chunks(script_text, settings.tts_chunk_chars) or [script_text]
        for ci, chunk in enumerate(chunks, start=1):
            audio_bytes = _synthesize_with_retry(tts, voice, chunk)
            ext = ".mp3" if audio_bytes[:2] != b"RI" else ".wav"
            audio_path = audio_dir / f"seg_{i:03d}_{ci:02d}{ext}"
            audio_path.write_bytes(audio_bytes)
            scripts.append(
                {
                    "page_no": i,
                    "chunk_no": ci,
                    "image": image,
                    "script_text": chunk,
                    "source": source,
                    "tts_audio": str(audio_path),
                    "audio_duration": probe_duration(str(audio_path)) or 0.0,
                }
            )
            total_chunks += 1

        if i % 5 == 0 or i == len(page_images):
            print(f"[{NodeName.SCRIPT}] {i}/{len(page_images)} 页配音完成"
                  f"（累计 {total_chunks} 段），耗时 {time.time() - t0:.1f}s")

    return Command(update={"scripts": scripts, "error": None})
