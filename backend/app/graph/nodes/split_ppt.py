"""节点二：split_ppt（§5.2 逐页拆图 + 备注解析）。

LibreOffice headless → pdf → pdftoppm(180 DPI) → page-001.png...
python-pptx 读取每页备注。
空幻灯片（0 页）抛 PPTEmptyError → 图失败 → 任务 FAILED（§5.2 边界情况，不进入 HITL）。
"""
from __future__ import annotations

from typing import Any

from langgraph.types import Command

from ...config import settings
from ...services.ppt2pdf import PPTEmptyError, PPTError, convert_ppt_to_images


def split_ppt(state: dict[str, Any]) -> Command:
    task_id = state["task_id"]
    ppt_path = state["ppt_path"]
    out_dir = settings.artifact_root / task_id / "pages"
    try:
        page_images, page_notes = convert_ppt_to_images(str(ppt_path), str(out_dir))
    except PPTEmptyError as exc:
        raise RuntimeError(f"PPT 拆图为空（0 页或渲染失败），不可恢复：{exc}") from exc
    except PPTError as exc:
        # 其他不可恢复错误同样 FAILED（§10：不进入 HITL）
        raise RuntimeError(f"PPT 拆图失败，不可恢复：{exc}") from exc
    return Command(
        update={
            "page_images": page_images,
            "page_notes": page_notes,
            "error": None,
        }
    )
