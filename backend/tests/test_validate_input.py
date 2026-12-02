"""节点一单测：要素校验纯函数（§15：节点纯函数校验逻辑）。"""
from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from app.graph.nodes.validate_input import (
    _collect_missing,
    _field_valid,
    validate_input,
)
from app.providers import get_registry


def _make_pptx(path: Path) -> Path:
    """构造一个最小合法 .pptx（zip 容器即可通过校验，内容解析在 split 节点已被桩化）。"""
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
    return path


def _make_image(path: Path, suffix=".png") -> Path:
    path.write_bytes(b"\x89PNG\r\n\x1a\nfake")
    return path


class TestFieldValid:
    def test_ppt_missing(self):
        reg = get_registry()
        ok, msg = _field_valid({}, "ppt_path", reg)
        assert not ok and "未提供" in msg

    def test_ppt_not_exists(self, tmp_path):
        ok, _ = _field_valid({"ppt_path": str(tmp_path / "nope.pptx")}, "ppt_path", get_registry())
        assert not ok

    def test_ppt_bad_suffix(self, tmp_path):
        f = _make_pptx(tmp_path / "a.doc")
        ok, _ = _field_valid({"ppt_path": str(f)}, "ppt_path", get_registry())
        assert not ok

    def test_ppt_corrupted(self, tmp_path):
        f = tmp_path / "corrupt.pptx"
        f.write_bytes(b"not a zip at all")
        ok, reason = _field_valid({"ppt_path": str(f)}, "ppt_path", get_registry())
        assert not ok and "损坏" in reason

    def test_ppt_valid(self, tmp_path):
        f = _make_pptx(tmp_path / "ok.pptx")
        ok, _ = _field_valid({"ppt_path": str(f)}, "ppt_path", get_registry())
        assert ok

    def test_image_valid_and_bad_suffix(self, tmp_path):
        reg = get_registry()
        img = _make_image(tmp_path / "persona.png")
        ok, _ = _field_valid({"persona_image": str(img)}, "persona_image", reg)
        assert ok
        bad = tmp_path / "bg.gif"
        bad.write_bytes(b"GIF89a")
        ok, _ = _field_valid({"background_image": str(bad)}, "background_image", reg)
        assert not ok

    def test_tts_choice_routing(self):
        reg = get_registry()
        ok, _ = _field_valid({"tts_choice": "mock_tts:silent-default"}, "tts_choice", reg)
        assert ok
        ok, reason = _field_valid({"tts_choice": "nope:voice"}, "tts_choice", reg)
        assert not ok and "nope" in reason


class TestCollectMissing:
    def test_all_present(self, tmp_path):
        state = {
            "ppt_path": str(_make_pptx(tmp_path / "a.pptx")),
            "persona_image": str(_make_image(tmp_path / "p.png")),
            "background_image": str(_make_image(tmp_path / "b.jpg")),
            "tts_choice": "mock_tts:silent-default",
        }
        missing, _ = _collect_missing(state, get_registry())
        assert missing == []

    def test_partial_missing(self, tmp_path):
        state = {"ppt_path": str(_make_pptx(tmp_path / "a.pptx"))}
        missing, _ = _collect_missing(state, get_registry())
        assert set(missing) == {"persona_image", "background_image", "tts_choice"}
