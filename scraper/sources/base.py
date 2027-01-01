"""站点适配器的公共设施: HTTP 客户端、限速、错误类型。"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36 gfriends-info/0.1"
)


class SourceError(RuntimeError):
    """单个站点失败: 网络、反爬、解析不到,都归到这里,由上层熔断。"""


@dataclass
class SourceResult:
    """一个站点对某个演员的抓取结果;字段与 ``scraper.models.make_record`` 对齐。"""

    fields: dict[str, Any] = field(default_factory=dict)
    aliases: list[str] = field(default_factory=list)
    image_urls: list[str] = field(default_factory=list)
    provider_id: str | None = None
    source_url: str | None = None


class RateLimiter:
    """按站点独立限速: 默认 1 请求/秒。"""

    def __init__(self, per_second: float = 1.0) -> None:
        self.interval = 1.0 / per_second if per_second > 0 else 0.0
        self._last = 0.0

    async def wait(self) -> None:
        if self.interval <= 0:
            return
        now = time.monotonic()
        delay = self._last + self.interval - now
        if delay > 0:
            await asyncio.sleep(delay)
        self._last = time.monotonic()


def make_client(timeout: float = 20.0) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=httpx.Timeout(timeout),
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT, "Accept-Language": "ja,en;q=0.8,zh-CN;q=0.6"},
    )


async def get_text(client: httpx.AsyncClient, url: str, **kwargs: Any) -> str:
    try:
        response = await client.get(url, **kwargs)
    except httpx.HTTPError as exc:
        raise SourceError(f"{url} 请求失败: {exc}") from exc
    if response.status_code >= 400:
        raise SourceError(f"{url} 状态 {response.status_code}")
    response.encoding = response.encoding or "utf-8"
    return response.text
