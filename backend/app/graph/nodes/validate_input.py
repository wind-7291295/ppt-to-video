"""节点一：validate_input（§5.1 要素校验 + HITL）。

- 四要素任一缺失/无效 → interrupt() 挂起，抛缺失清单给前端；
- 前端补齐后以 Command(resume=补齐数据) 恢复，函数在 interrupt() 处继续执行、
  把补齐字段写回状态后再次复检（§8.2 注：补齐后仍校验直到四要素齐全，可多轮）；
- 全部通过 → validated=True，进入拆图节点。

说明：LangGraph 中 resume 数据是 interrupt() 的返回值，必须手动写回 state 并随
Command(update=...) 返回，后续节点才拿得到补齐的要素（修正文档 §4.2 示例的省略）。
"""
from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

from langgraph.types import Command, interrupt

from ...providers import Registry, get_registry
from ...services.ppt2pdf import IMAGE_EXTS, PPT_EXTS
from ..state import NodeName

REQUIRED_FIELDS: dict[str, str] = {
    "ppt_path": "PPT/PPTX 附件",
    "persona_image": "人物模型图片",
    "background_image": "背景模型图片",
    "tts_choice": "语音 TTS 选择",
}


def _field_valid(state: dict, key: str, registry: Registry) -> tuple[bool, str]:
    """校验单个要素：非空 + 文件存在/格式/注册有效（§5.1 处理逻辑 1-2）。"""
    value = state.get(key)
    if not value:
        return False, f"{REQUIRED_FIELDS[key]}未提供"

    if key == "ppt_path":
        path = Path(value)
        if not path.is_file():
            return False, f"PPT 文件不存在: {value}"
        if path.suffix.lower() not in PPT_EXTS:
            return False, f"PPT 后缀不支持: {path.suffix}（支持 {PPT_EXTS}）"
        if path.suffix.lower() == ".pptx" and not zipfile.is_zipfile(path):
            # pptx 本质是 zip；损坏文件走 HITL 请用户重传（§5.1 异常处理）
            # .ppt 为老二进制格式，不是 zip，不能据此判定损坏（§5.2 边界情况）
            return False, "PPT 文件已损坏，请重新上传"
        return True, ""

    if key in ("persona_image", "background_image"):
        path = Path(value)
        if not path.is_file():
            return False, f"图片文件不存在: {value}"
        if path.suffix.lower() not in IMAGE_EXTS:
            return False, f"图片格式不支持: {path.suffix}（支持 {IMAGE_EXTS}）"
        return True, ""

    if key == "tts_choice":
        try:
            registry.resolve_voice(value)
            return True, ""
        except KeyError as exc:
            return False, str(exc)
    return False, f"未知要素: {key}"


def _collect_missing(state: dict, registry: Registry) -> tuple[list[str], dict[str, str]]:
    missing: list[str] = []
    reasons: dict[str, str] = {}
    for key in REQUIRED_FIELDS:
        ok, reason = _field_valid(state, key, registry=registry)
        if not ok:
            missing.append(key)
            reasons[key] = reason
    return missing, reasons


def validate_input(state: dict[str, Any]) -> Command:
    """要素校验节点（纯函数；镜像/进度写穿由 builder 的 hook 负责）。"""
    registry = get_registry()
    updates: dict[str, Any] = {}

    while True:
        missing, reasons = _collect_missing(state, registry)
        if not missing:
            break
        result = interrupt(
            {"event": "waiting_input", "missing": missing, "reasons": reasons,
             "node": NodeName.VALIDATE, "task_id": state.get("task_id")}
        )
        if not isinstance(result, dict) or not result:
            raise RuntimeError("HITL 补齐数据为空，无法恢复")
        for key in missing:
            val = result.get(key)
            if val:
                state[key] = val
                updates[key] = val

    updates.update({"validated": True, "missing": [], "error": None})
    return Command(update=updates)
