"""Provider 注册表（§5.6）：视频 / TTS / 视觉统一注册、路由与音色解析。

- 流程编排只面向 Registry 取 Provider，新增模型仅需实现接口并注册，编排零改动。
- build_registry(settings) 依据配置（APP_MOCK / 密钥）选择真实实现或 Mock 桩。
"""
from __future__ import annotations

from typing import Optional

from ..config import Settings, settings as global_settings
from .video import (
    KlingProvider,
    MockVideoProvider,
    RunwayProvider,
    Seed3DProvider,
    SeedanceProvider,
    VeoProvider,
    VideoProvider,
)
from .video.base import VideoResult as ProviderResult  # §5.6 query_status 返回类型
from .tts import AzureTTSProvider, EdgeTTSProvider, MockTTS, TTSProvider, TTSVoice
from .vision import MockVisionProvider, OpenAIVisionProvider, VisionProvider


class Registry:
    """Provider 注册中心。"""

    def __init__(self) -> None:
        self._video: dict[str, VideoProvider] = {}
        self._tts: dict[str, TTSProvider] = {}
        self._vision: dict[str, VisionProvider] = {}
        self.default_video: str = ""
        self.default_tts: str = ""
        self.default_vision: str = ""

    # ---------- 注册 ----------
    def register_video(self, provider: VideoProvider, default: bool = False) -> None:
        self._video[provider.name] = provider
        if default:
            self.default_video = provider.name

    def register_tts(self, provider: TTSProvider, default: bool = False) -> None:
        self._tts[provider.name] = provider
        if default:
            self.default_tts = provider.name

    def register_vision(self, provider: VisionProvider, default: bool = False) -> None:
        self._vision[provider.name] = provider
        if default:
            self.default_vision = provider.name

    # ---------- 查询 ----------
    def get_video(self, name: str | None = None) -> VideoProvider:
        name = name or self.default_video
        return self._video[name]

    def get_tts(self, name: str | None = None) -> TTSProvider:
        name = name or self.default_tts
        return self._tts[name]

    def get_vision(self, name: str | None = None) -> VisionProvider:
        name = name or self.default_vision
        return self._vision[name]

    def has_tts(self, name: str) -> bool:
        return name in self._tts

    def tts_options(self) -> list[dict]:
        """前端下拉数据（§9.1 / B.6）：GET /api/tts/options。"""
        out = []
        for provider in self._tts.values():
            for v in provider.voices():
                out.append(
                    {
                        "provider": v.provider,
                        "voice": v.voice,
                        "label": v.label,
                        "preview_url": v.preview_url,
                        "alias": f"{v.provider}:{v.voice}",
                    }
                )
        return out

    def resolve_voice(self, tts_choice: str) -> tuple[str, str]:
        """解析 `provider:voice` 别名（B.6）；无前缀时使用默认 TTS provider。"""
        if ":" in tts_choice:
            provider, voice = tts_choice.split(":", 1)
        else:
            provider, voice = self.default_tts, tts_choice
        if provider not in self._tts:
            raise KeyError(f"未注册的 TTS provider: {provider}（可选：{sorted(self._tts)}）")
        return provider, voice


_registry: Optional[Registry] = None


def register_provider(provider, kind: str = "video", default: bool = False) -> None:
    """测试注入入口：向当前注册表注册任意实现。"""
    reg = get_registry(rebuild=False)
    if kind == "video":
        reg.register_video(provider, default=default)
    elif kind == "tts":
        reg.register_tts(provider, default=default)
    elif kind == "vision":
        reg.register_vision(provider, default=default)
    else:
        raise ValueError(f"未知 kind: {kind}")


def get_registry(rebuild: bool = False) -> Registry:
    """全局注册表（懒构建）。rebuild=True 时按最新配置重建（测试/热切换）。"""
    global _registry
    if _registry is None or rebuild:
        _registry = build_registry(global_settings)
    return _registry


def build_registry(cfg: Settings) -> Registry:
    """依据配置构建注册表。Mock 模式无需任何外部密钥。"""
    reg = Registry()

    # —— 视频 / 3D 生成 ——
    if cfg.mock_enabled:
        reg.register_video(MockVideoProvider(), default=True)
    elif cfg.video_provider == "seed3d":
        reg.register_video(Seed3DProvider(), default=True)
        for cls in (SeedanceProvider, KlingProvider, RunwayProvider, VeoProvider):
            try:
                reg.register_video(cls())
            except RuntimeError:
                pass  # 未配置密钥的预留实现不注册（§5.6 预留）
    else:
        reg.register_video(SeedanceProvider(), default=True)
        for cls in (KlingProvider, RunwayProvider, VeoProvider):
            try:
                reg.register_video(cls())
            except RuntimeError:
                pass  # 未配置密钥的预留实现不注册（§5.6 预留）

    # —— TTS ——
    tts_classes: dict[str, type[TTSProvider]] = {
        "edge_tts": EdgeTTSProvider,
        "azure": AzureTTSProvider,
    }
    if cfg.mock_enabled:
        tts_classes["mock"] = MockTTS
    default_tts_name = "mock" if cfg.mock_enabled else (cfg.tts_provider or "edge_tts")
    registered_tts: list[str] = []
    for name, cls in tts_classes.items():
        try:
            reg.register_tts(cls())
            registered_tts.append(name)
        except RuntimeError:
            pass  # 密钥缺失的真实实现不注册
    if default_tts_name not in registered_tts:
        # 配置的默认不可用时兜底 Mock，保证流程可跑
        reg.register_tts(MockTTS(), default=True)
    else:
        reg.default_tts = default_tts_name

    # —— 视觉 ——
    if cfg.mock_enabled or not (cfg.vision_api_base and cfg.vision_api_key):
        reg.register_vision(MockVisionProvider(), default=True)
    else:
        reg.register_vision(OpenAIVisionProvider(), default=True)

    return reg
