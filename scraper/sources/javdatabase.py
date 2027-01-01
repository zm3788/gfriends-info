"""JavDatabase 适配器: 生日、身高、三围、别名(英文站,字段用英文标签)。

CI 侧可达。搜索 ``/?s=<名字>`` 返回的页面里有 ``/idols/<slug>/`` 链接,slug 是罗马字
(``yua-mikami``),中文/日文名字对不上,所以**只认链接文字里带目标名字的那一条**;
认不出就返回 ``None``,不拿第一条凑数 —— 串到别人身上比没有数据更糟。
"""

from __future__ import annotations

import re
from urllib.parse import quote

from scraper.sources.base import RateLimiter, SourceError, SourceResult, get_text, make_client
from scraper.sources.generic import extract_profile

BASE = "https://www.javdatabase.com"
SEARCH = BASE + "/?s={q}"
LINK = re.compile(r'<a[^>]+href="(https://www\.javdatabase\.com/idols/[^"]+/?)"[^>]*>(.*?)</a>', re.S)
TAGS = re.compile(r"<[^>]+>")


def _pick(html: str, name: str) -> str | None:
    for href, text in LINK.findall(html):
        label = TAGS.sub(" ", text).strip()
        if name and (name in label or label in name):
            return href
    return None


def parse_idol(html: str, url: str) -> SourceResult | None:
    result = extract_profile(html, url)
    if result is None:
        return None
    slug = url.rstrip("/").rsplit("/", 1)[-1]
    result.provider_id = slug
    result.source_url = url
    return result


async def profile(name: str, limiter: RateLimiter | None = None) -> SourceResult | None:
    limiter = limiter or RateLimiter(0.5)
    async with make_client(timeout=25.0) as client:
        await limiter.wait()
        search_html = await get_text(client, SEARCH.format(q=quote(name)))
        href = _pick(search_html, name)
        if not href:
            return None
        await limiter.wait()
        page = await get_text(client, href)
    return parse_idol(page, href)
