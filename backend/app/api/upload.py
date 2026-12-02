"""POST /api/upload 上传接口（§8.1）：PPT/图片类型与大小校验，落用户独立目录（§8.4）。"""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, Header, UploadFile

from ..config import settings
from ..services.ppt2pdf import IMAGE_EXTS, PPT_EXTS
from .common import err, ok

router = APIRouter(prefix="/api")


@router.post("/upload")
async def upload_file(
    file: UploadFile = File(...),
    x_session_id: Optional[str] = Header(default=None),
    x_user_id: Optional[str] = Header(default=None),
):
    """上传文件（ppt/pptx、人物图、背景图），返回落盘路径与类型（§8.1）。"""
    user_id = x_user_id or "anonymous"
    filename = file.filename or "upload"
    suffix = Path(filename).suffix.lower()
    kind: str | None = None
    if suffix in PPT_EXTS:
        kind = "ppt"
    elif suffix in IMAGE_EXTS:
        kind = "image"
    else:
        return err("BAD_FILE", f"文件类型不支持: {suffix}（支持 ppt/pptx 与 {IMAGE_EXTS}）")

    max_size = settings.max_ppt_size if kind == "ppt" else settings.max_image_size
    dest_dir = settings.upload_root / user_id
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / filename

    # 流式写入 + 大小限制（§14 安全：类型/大小校验）
    written = 0
    with dest.open("wb") as out:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            written += len(chunk)
            if written > max_size:
                out.close()
                dest.unlink(missing_ok=True)
                limit_mb = max_size // (1024 * 1024)
                return err("FILE_TOO_LARGE", f"文件超过大小限制 {limit_mb}MB（§9.3）")
            out.write(chunk)

    if written == 0:
        dest.unlink(missing_ok=True)
        return err("BAD_FILE", "空文件，请重新上传")

    return ok(
        {
            "path": str(dest),           # 后续创建任务的引用路径
            "name": filename,
            "kind": kind,
            "size": written,
        },
        message="上传成功",
    )
