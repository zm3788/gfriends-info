"""站点适配器的公共设施: HTTP 客户端、限速、错误类型。"""

from __future__ import annotations

import asyncio
import os
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

#: 用完整的 Chrome 指纹;部分站点的 WAF 直接按 UA 拦非浏览器客户端
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

BROWSER_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "ja,en-US;q=0.8,en;q=0.7,zh-CN;q=0.6",
    # 不要手写 Accept-Encoding: 客户端能解哪些编码要交给 httpx 自己声明。
    # 手写 "gzip, deflate, br" 而环境里没有 brotli 解码器时,拿回来的是未解压的二进制,
    # 页面被当成"没有链接的空壳",探针上表现为所有站都是 0 个详情链接。
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
}


class SourceError(RuntimeError):
    """单个站点失败: 网络、反爬、解析不到,都归到这里,由上层熔断。"""


def name_matches(label: str, name: str, hints: "tuple[str, ...] | list[str]" = ()) -> str | None:
    """搜索结果里的一行名字是否就是目标本人;命中就返回对上的那个写法。

    只认"互相包含": ``name in label or label in name``。主名对不上时再拿别名试 ——
    同一个人换写法(汉字 / 假名 / 罗马字)在源站的列表里很常见,不认别名就等于放弃这些页。

    用法约定: 所有适配器的 ``profile`` 都接受可选 ``hints``(别名列表)。能按列表文字
    挑结果的站(minnano、javdatabase、javdb)用它提高命中;**不额外发请求**,只是匹配时多看几个写法。
    """
    label = (label or "").strip()
    if not label:
        return None
    for candidate in (name, *hints):
        if candidate and (candidate in label or label in candidate):
            return candidate
    return None


@dataclass
class SourceResult:
    """一个站点对某个演员的抓取结果;字段与 ``scraper.models.make_record`` 对齐。"""

    fields: dict[str, Any] = field(default_factory=dict)
    aliases: list[str] = field(default_factory=list)
    image_urls: list[str] = field(default_factory=list)
    provider_id: str | None = None
    source_url: str | None = None


class RateLimiter:
    """按站点独立限速: 默认 1 请求/秒。

    要在多个名字之间保持节奏,必须共用同一个实例 —— 每次抓取新建一个实例等于不限速。
    """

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


def proxy_url() -> str | None:
    """出口代理: ``PROXY_URL`` 优先,退回标准 ``HTTPS_PROXY``。"""
    for key in ("PROXY_URL", "HTTPS_PROXY", "ALL_PROXY"):
        value = os.environ.get(key)
        if value and value.strip():
            return value.strip()
    return None


def make_client(
    timeout: float = 20.0,
    headers: dict[str, str] | None = None,
    proxy: str | None = None,
) -> httpx.AsyncClient:
    merged = dict(BROWSER_HEADERS)
    if headers:
        merged.update(headers)
    # 国内直连会被 SNI 掐断的站点(minnano 等)靠 PROXY_URL 走本机代理,
    # CI 里则可以把代理地址放进 GitHub Actions secrets 当环境变量。
    http_proxy = proxy or proxy_url()
    return httpx.AsyncClient(
        timeout=httpx.Timeout(timeout),
        follow_redirects=True,
        headers=merged,
        proxy=http_proxy,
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
