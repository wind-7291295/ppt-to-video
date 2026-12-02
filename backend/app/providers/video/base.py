"""视频生成 Provider 抽象（§5.6）。

接口语义（与附录 B.2/B.3 的 Seedance 异步任务对齐）：
create_task() 提交单段生成任务 -> task_id；
query_status() 轮询状态（pending/running/success/failed）；
download_to() 将结果视频落盘。
"""
from __future__ import annotations

import abc
import math
from dataclasses import dataclass, field
from typing import Literal, Optional


@dataclass
class VideoResult:
    status: Literal["pending", "running", "success", "failed"]
    video_url: Optional[str] = None   # status=success 时可见
    error: Optional[str] = None       # status=failed 时的原因
    usage: dict = field(default_factory=dict)  # tokens / 计费进度等透传


class ProviderFatalError(Exception):
    """不可重试的 Provider 错误（鉴权失败 / 模型未开通 / 模型不存在等）。

    节点收到该异常应立即停止本段重试，不再做指数退避。
    """


class VideoProvider(abc.ABC):
    name: str = "base"

    @abc.abstractmethod
    def create_task(self, prompt: str, persona: str, bg: str, audio: str,
                    duration: Optional[float] = None) -> str:
        """提交单段生成任务，返回任务 id。duration 为目标视频段时长（秒）。"""

    @staticmethod
    def clamp_duration(seconds: Optional[float], default: int = 8,
                       minimum: int = 4, maximum: int = 15) -> int:
        """按模型单段时长上下限取整裁剪（Seedance 2.0 合法区间 4~15s）。"""
        if not seconds or seconds <= 0:
            target = default
        else:
            target = math.ceil(seconds)
        return max(minimum, min(maximum, target))

    @abc.abstractmethod
    def query_status(self, task_id: str) -> VideoResult:
        """查询任务状态：pending / running / success / failed。"""

    def download_to(self, task_id: str, dest: str) -> str:
        """下载结果视频到 dest，返回本地路径（默认实现用 URLLib 抓取 video_url）。"""
        import shutil
        import urllib.request
        from urllib.parse import urlparse

        result = self.query_status(task_id)
        if result.status != "success" or not result.video_url:
            raise RuntimeError(f"task {task_id} 未成功，无法下载")
        url = result.video_url
        if url.startswith("/"):  # 本地文件路径
            shutil.copy2(url, dest)
            return dest
        if url.startswith(("http://", "https://")):
            if urlparse(url).scheme not in ("http", "https"):
                raise RuntimeError(f"不支持的下载地址: {url}")
            with urllib.request.urlopen(url, timeout=120) as resp, open(dest, "wb") as fh:
                shutil.copyfileobj(resp, fh)
            return dest
        # mock 等自定义协议由子类覆盖
        raise NotImplementedError(f"provider {self.name} 未实现 download_to")
