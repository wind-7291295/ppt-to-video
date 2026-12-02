"""ffmpeg 合片服务（§5.5）：音视频合流、静态兜底片段、拼接、统一转码。"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Optional

from ..config import settings

_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")


class FFMergeError(Exception):
    """ffmpeg 合片失败（节点捕获后抛错 → FAILED）。"""


def _bin(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise FFMergeError(f"缺少依赖二进制: {name}（需安装 ffmpeg/ffprobe，§11 宿主依赖）")
    return path


def run_ffmpeg(args: list[str], timeout: int = 600) -> None:
    proc = subprocess.run([_bin(settings.ffmpeg_bin), "-y", *args],
                          capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise FFMergeError(f"ffmpeg 失败: {' '.join(args)}\n{proc.stderr[-3000:]}")


def probe_duration(path: str) -> float:
    """取媒体时长（秒）。优先 ffprobe；缺失时用 ffmpeg -i 解析 stderr 的 Duration 行。"""
    if not Path(path).is_file():
        return 0.0
    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        try:
            proc = subprocess.run(
                [ffprobe, "-v", "error", "-show_entries", "format=duration",
                 "-of", "json", path],
                capture_output=True, text=True, timeout=60,
            )
            data = json.loads(proc.stdout or "{}")
            return float(data["format"]["duration"])
        except Exception:
            pass
    # 无 ffprobe 兜底：ffmpeg -i 会在 stderr 打印 "Duration: HH:MM:SS.xx"
    try:
        proc = subprocess.run(
            [settings.ffmpeg_bin, "-i", path],
            capture_output=True, text=True, timeout=30,
        )
        match = _DURATION_RE.search(proc.stderr or "")
        if match:
            h, m, s = match.groups()
            return int(h) * 3600 + int(m) * 60 + float(s)
    except Exception:
        pass
    return 0.0


def probe_size(path: str) -> int:
    try:
        return Path(path).stat().st_size
    except OSError:
        return 0


def mux_audio_video(seg_video: str, seg_audio: Optional[str], out: str) -> str:
    """段落视频 + 本段配音混流（§5.5 步骤 1）。无配音则仅视频转 mux。"""
    if seg_audio:
        args = [
            "-i", seg_video, "-i", seg_audio,
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy", "-c:a", "aac", "-shortest",
        ]
    else:
        args = ["-i", seg_video, "-c:v", "copy", "-an"]
    args += [out]
    run_ffmpeg(args)
    if not Path(out).is_file():
        raise FFMergeError(f"混流产物缺失: {out}")
    return out


def build_static_segment(
    bg_image: str,
    audio: str,
    out: str,
    subtitle: Optional[str] = None,
    size: str = "1920x1080",
) -> str:
    """降级兜底片段（§5.5 / §10）：静态背景图 + 配音，输出统一规格 MP4。

    说明：字幕烧录依赖 drawtext + 可用 CJK 字体，Windows 免安装 ffmpeg 下字体路径
    解析不稳定，为保证降级链路一定能出片，此处不内嵌字幕；subtitle 参数保留兼容接口。
    """
    if not Path(bg_image).is_file():
        raise FFMergeError(f"降级段背景图缺失: {bg_image}")
    duration = probe_duration(audio) or max(probe_duration(bg_image), 5.0)
    # 统一缩放到目标尺寸并补边（宽高为偶数，满足 libx264 编码要求）
    pad_w, pad_h = size.split("x")
    vf = (
        f"scale={size}:force_original_aspect_ratio=decrease,"
        f"pad={pad_w}:{pad_h}:(ow-iw)/2:(oh-ih)/2:color=black"
    )
    run_ffmpeg([
        "-loop", "1", "-i", bg_image, "-i", audio,
        "-vf", vf, "-t", f"{duration:.2f}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-shortest", out,
    ])
    return out


def concat_videos(video_paths: list[str], out: str) -> str:
    """按页序拼接（§5.5 步骤 2），输出统一规格：H.264+AAC / 1920x1080 / ≤8Mbps。"""
    if not video_paths:
        raise FFMergeError("无段落视频可拼接")
    out_path = Path(out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    list_file = out_path.parent / f"{out_path.stem}.concat.txt"
    with list_file.open("w", encoding="utf-8") as fh:
        for v in video_paths:
            fh.write(f"file '{Path(v).resolve()}'\n")
    try:
        run_ffmpeg([
            "-f", "concat", "-safe", "0", "-i", str(list_file),
            "-c:v", "libx264", "-crf", "21", "-preset", "medium",
            "-maxrate", "8M", "-bufsize", "16M",
            "-vf", "scale=1920:1080:force_original_aspect_ratio=decrease,"
                   "pad=1920:1080:(ow-iw)/2:(oh-ih)/2",
            "-r", "30", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", str(out_path),
        ], timeout=1800)
    finally:
        list_file.unlink(missing_ok=True)
    if not out_path.is_file():
        raise FFMergeError(f"拼接产物缺失: {out}")
    return str(out_path)
