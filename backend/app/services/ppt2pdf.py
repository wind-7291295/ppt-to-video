"""PPT → 逐页 PNG（§5.2）：LibreOffice headless + pdftoppm + python-pptx 备注解析。

管线（保真优先）：
  .ppt/.pptx  --LibreOffice-->  pdf  --pdftoppm(-r 180)-->  page-01.png ...
  同时 python-pptx 读取每页备注（page_notes，无备注为 None）。
"""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

from ..config import settings

PPT_EXTS = (".ppt", ".pptx")
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")


class PPTError(Exception):
    """不可恢复的 PPT 处理错误（§4.4 → FAILED，设计文档 §5.1/§5.2）。"""


class PPTEmptyError(PPTError):
    """空幻灯片（0 页）。"""


def require_binaries() -> None:
    name = settings.libreoffice_bin
    if not shutil.which(name):
        raise PPTError(f"缺少依赖二进制: {name}（需安装 libreoffice，宿主依赖见 §11）")
    if not shutil.which(settings.poppler_bin) and not _has_pymupdf():
        raise PPTError(
            f"缺少依赖二进制: {settings.poppler_bin}（需安装 poppler-utils，"
            "或安装 pymupdf 作为 PDF 渲染兜底）"
        )


def _has_pymupdf() -> bool:
    try:
        import pymupdf  # noqa: F401
    except ImportError:
        return False
    return True


def _pdf_to_pngs(pdf_path: Path, base: Path, dpi: int) -> None:
    """PDF → 逐页 PNG（page-001.png…）。优先 pdftoppm；缺失时用 PyMuPDF 兜底。

    Windows 本地开发常常只有 LibreOffice、没有 poppler，此兜底让拆图流程可跑通，
    输出命名与 pdftoppm 对齐（page-XXX.png），后续逻辑无需区分来源。
    """
    if shutil.which(settings.poppler_bin):
        _run([settings.poppler_bin, "-png", "-r", str(dpi), str(pdf_path), str(base)])
        return
    import pymupdf

    doc = pymupdf.open(str(pdf_path))
    try:
        zoom = dpi / 72.0
        matrix = pymupdf.Matrix(zoom, zoom)
        for idx, page in enumerate(doc, start=1):
            pix = page.get_pixmap(matrix=matrix, alpha=False)
            pix.save(str(base.with_name(f"{base.name}-{idx:03d}.png")))
    finally:
        doc.close()


def _run(cmd: list[str], cwd: str | None = None) -> None:
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=600)
    if proc.returncode != 0:
        raise PPTError(f"命令失败: {' '.join(cmd)}\n{proc.stderr[-2000:]}")


def convert_to_pptx(ppt_path: str, out_dir: str) -> str:
    """老格式 .ppt 统一转 .pptx（§5.2 边界情况）。"""
    src = Path(ppt_path)
    if src.suffix.lower() == ".pptx":
        return str(src)
    _run([settings.libreoffice_bin, "--headless", "--convert-to", "pptx",
          "--outdir", out_dir, str(src)])
    out = Path(out_dir) / f"{src.stem}.pptx"
    if not out.exists():
        raise PPTError(f"PPT 转 PPTX 失败: {src.name}")
    return str(out)


def _read_notes(pptx_path: str) -> list[Optional[str]]:
    from pptx import Presentation

    try:
        prs = Presentation(pptx_path)
    except Exception as exc:
        raise PPTError(f"PPT 文件损坏，无法解析: {exc}") from exc
    notes: list[Optional[str]] = []
    for slide in prs.slides:
        if slide.has_notes_slide:
            text = slide.notes_slide.notes_text_frame.text or ""
            notes.append(text.strip() or None)
        else:
            notes.append(None)
    return notes


def convert_ppt_to_images(
    ppt_path: str,
    out_dir: str,
    dpi: int = 180,
) -> tuple[list[str], list[Optional[str]]]:
    """逐页渲染 PNG 并读取备注。返回 (page_images, page_notes)。"""
    require_binaries()
    src = Path(ppt_path)
    if not src.is_file():
        raise PPTError(f"PPT 文件不存在: {ppt_path}")
    if src.suffix.lower() not in PPT_EXTS:
        raise PPTError(f"不支持的 PPT 后缀: {src.suffix}（支持 {PPT_EXTS}）")

    out_root = Path(out_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    workdir = Path(tempfile.mkdtemp(prefix="ppt2video_", dir=str(out_root)))

    try:
        pptx_path = convert_to_pptx(str(src), str(workdir))
        # 1) pptx → pdf（保真渲染）
        _run([settings.libreoffice_bin, "--headless", "--convert-to", "pdf",
              "--outdir", str(workdir), pptx_path])
        pdf_candidates = [p for p in workdir.iterdir() if p.suffix.lower() == ".pdf"]
        if not pdf_candidates:
            raise PPTError("LibreOffice 未产出 PDF，转换失败")
        pdf_path = pdf_candidates[0]

        # 2) pdf → 逐页 PNG（180 DPI，3 位编号 page-001.png）
        base = workdir / "page"
        _pdf_to_pngs(pdf_path, base, dpi)
        images = sorted(
            [str(p) for p in workdir.glob("page-*.png")],
            key=lambda p: _page_sort_key(Path(p).name),
        )
        # 兼容 page-01.png / page-1.png 编号格式
        if not images:
            images = sorted(
                [str(p) for p in workdir.glob("page*.png")],
                key=lambda p: _page_sort_key(Path(p).name),
            )
        if not images:
            raise PPTEmptyError("PPT 拆图为空：未渲染出任何页面（0 页或渲染失败）")

        # 3) 备注
        notes = _read_notes(pptx_path)

        # 4) 产物图片移出临时目录（返回的必须是 out_dir 下长期有效的路径）
        moved: list[str] = []
        for img in images:
            dest = out_root / Path(img).name
            shutil.move(str(img), str(dest))
            moved.append(str(dest))
        return moved, notes
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def _page_sort_key(name: str) -> tuple[int, int]:
    m = re.search(r"(\d+)", name)
    return (int(m.group(1)) if m else 9999, name)
