"""测试夹具：Mock 模式 + 临时目录 + 外部二进制桩化（离线可跑，§15）。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

# —— 在任何业务模块 import 之前设置环境（settings/config import 时读取）——
TEST_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(TEST_ROOT.parent))  # 保证 `app` 可导入

os.environ.setdefault("APP_MOCK", "1")
os.environ["REDIS_URL"] = ""                      # 无 Redis：走进程内降级（§6.3 兜底）
os.environ["SQLITE_PATH"] = str(TEST_ROOT / ".tmp" / "test_memory.db")
os.environ["UPLOAD_DIR"] = str(TEST_ROOT / ".tmp" / "uploads")
os.environ["ARTIFACT_DIR"] = str(TEST_ROOT / ".tmp" / "artifacts")
os.environ["LIBREOFFICE_BIN"] = "libreoffice"
os.environ["POPPLER_BIN"] = "pdftoppm"
os.environ["FFMPEG_BIN"] = "ffmpeg"

import pytest  # noqa: E402

from app.memory.redis_memory import RedisMemory  # noqa: E402
from app.memory.sqlite_store import SqliteStore  # noqa: E402
from app.providers import get_registry  # noqa: E402


@pytest.fixture()
def tmp_env(tmp_path):
    """每个用例独立的 SQLite/产物目录（隔离测试数据）。"""
    db = tmp_path / "memory.db"
    uploads = tmp_path / "uploads"
    artifacts = tmp_path / "artifacts"
    store = SqliteStore(db)
    memory = RedisMemory("")
    yield {"store": store, "memory": memory, "root": tmp_path, "uploads": uploads, "artifacts": artifacts}
    store.close()


@pytest.fixture(autouse=True)
def _stub_external_bins(monkeypatch):
    """桩掉 ffmpeg 相关服务与拆图渲染：单测/图级/API 测试全部离线（§15）。

    注意：节点模块以 `from ...services.ffmpeg_merge import xxx` 的方式绑定了函数名，
    因此必须同时 patch 节点模块内的绑定，而不仅是服务模块。
    """
    import app.services.ffmpeg_merge as fm
    # 注意：nodes 包属性已被同名函数覆盖，`import ... as` 会拿到函数而非模块，
    # 必须用 importlib 取真实模块（用于 patch 节点内的导入绑定）
    import importlib

    def _node_mod(name):
        return importlib.import_module(f"app.graph.nodes.{name}")

    split_node = _node_mod("split_ppt")
    merge_node = _node_mod("merge_audio_video")
    script_node = _node_mod("script_generation")
    video_node = _node_mod("video_generation")

    def _fake_video_file(path: str) -> str:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(b"fake-video-data")
        return path

    fakes = {
        fm: {
            "mux_audio_video": lambda v, a, out: _fake_video_file(out),
            "concat_videos": lambda vids, out: _fake_video_file(out),
            "build_static_segment":
                lambda bg, audio, out, subtitle=None, size="1920x1080": _fake_video_file(out),
            "probe_duration": lambda p: 3.0,
            "probe_size": lambda p: 1024,
        },
        merge_node: {
            "mux_audio_video": lambda v, a, out: _fake_video_file(out),
            "concat_videos": lambda vids, out: _fake_video_file(out),
            "probe_duration": lambda p: 4.0,
            "probe_size": lambda p: 2048,
        },
        video_node: {
            "build_static_segment":
                lambda bg, audio, out, subtitle=None, size="1920x1080": _fake_video_file(out),
        },
        script_node: {
            "probe_duration": lambda p: 2.5,
        },
    }
    for mod, mapping in fakes.items():
        for name, impl in mapping.items():
            monkeypatch.setattr(mod, name, impl)

    # 拆图：LibreOffice/pdftoppm 不在测试环境 → 桩为「2 页图片 + 备注」
    def _fake_split(ppt_path, out_dir):
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        imgs = [str(out / f"page-{i:03d}.png") for i in (1, 2)]
        for p in imgs:
            Path(p).write_bytes(b"\x89PNG\r\n\x1a\n")
        return imgs, ["备注第一页", None]

    monkeypatch.setattr(split_node, "convert_ppt_to_images", _fake_split)


@pytest.fixture(scope="session", autouse=True)
def _clean_tmp_before_session():
    """测试前清理共享临时数据（SQLite 等）。"""
    tmp = TEST_ROOT / ".tmp"
    if tmp.exists():
        import shutil

        shutil.rmtree(tmp, ignore_errors=True)
    yield


@pytest.fixture(autouse=True)
def _registry_is_mock():
    """保证测试环境注册表为 Mock/可注入状态。"""
    reg = get_registry(rebuild=True)
    assert reg.get_video().name == "mock_video"
    return reg
