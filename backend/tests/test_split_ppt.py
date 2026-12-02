"""节点二单测（§5.2 / §15）：拆图逻辑（外部渲染命令桩化）。"""
from __future__ import annotations

import importlib

import pytest
from langgraph.types import Command

from app.services.ppt2pdf import PPTEmptyError, PPTError

# 注意：nodes 包属性被同名函数覆盖，`import pkg.mod as x` 会拿到函数，需 importlib 取模块
split_mod = importlib.import_module("app.graph.nodes.split_ppt")


class TestSplitPpt:
    def test_normal(self, monkeypatch, tmp_env):
        monkeypatch.setattr(
            split_mod,
            "convert_ppt_to_images",
            lambda ppt, out_dir: (["/o/page-001.png", "/o/page-002.png"], ["备注A", None]),
        )
        state = {"task_id": "t_1", "ppt_path": "/x/a.pptx"}
        result = split_mod.split_ppt(state)
        assert isinstance(result, Command)
        assert result.update["page_images"] == ["/o/page-001.png", "/o/page-002.png"]
        assert result.update["page_notes"] == ["备注A", None]

    def test_empty_ppt_is_fatal(self, monkeypatch, tmp_env):
        monkeypatch.setattr(split_mod, "convert_ppt_to_images",
                            lambda *a, **k: (_ for _ in ()).throw(PPTEmptyError("0 页")))

        with pytest.raises(RuntimeError, match="拆图为空"):
            split_mod.split_ppt({"task_id": "t_1", "ppt_path": "x.pptx"})

    def test_other_render_error_is_fatal(self, monkeypatch, tmp_env):
        monkeypatch.setattr(split_mod, "convert_ppt_to_images",
                            lambda *a, **k: (_ for _ in ()).throw(PPTError("libreoffice 缺失")))

        with pytest.raises(RuntimeError, match="拆图失败"):
            split_mod.split_ppt({"task_id": "t_1", "ppt_path": "x.pptx"})
