"""Minnano 适配器: 生日、身高、三围、罩杯、出生地。

未实测(本机网络到 minnano-av.com 握手即失败),逻辑按站点公开结构写:
搜索 ``search_result.php?search_scope=actress&search_word=<名字>``,从结果里取演员页
``actress<ID>.html``,再按表格标签取值。抓不到就返回 ``None``,不猜。
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

from scraper.sources.base import RateLimiter, SourceError, SourceResult, get_text, make_client

BASE = "https://www.minnano-av.com"
SEARCH = BASE + "/search_result.php?search_scope=actress&search_word={query}"
ACTOR_LINK = re.compile(r'href="(actress\d+\.html)"[^>]*>([^<]+)<')
NUMBER = re.compile(r"(\d{2,3})")
_HEIGHT = re.compile(r"T\s*(\d{2,3})")
_BUST = re.compile(r"B\s*(\d{2,3})")
_WAIST = re.compile(r"W\s*(\d{2,3})")
_HIP = re.compile(r"H\s*(\d{2,3})")
_CUP = re.compile(r"([A-K])カップ|カップ\s*([A-K])")
_BIRTH = re.compile(r"(\d{4})年\s*(\d{1,2})月\s*(\d{1,2})日")
_BIRTH_ISO = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})")
_PREF = re.compile(r"(?:出身地|出身)[^<]*</[^>]+>\s*<[^>]+>([^<]+)")


def _text(html: str) -> str:
    return re.sub(r"<[^>]+>", " ", html).replace("&nbsp;", " ")


def _pick(html: str, name: str) -> str | None:
    """在搜索结果里挑最像目标名字的演员页;名字不完全一致就不硬匹配。"""
    best: tuple[float, str] | None = None
    for href, label in ACTOR_LINK.findall(html):
        label = label.strip()
        if not label:
            continue
        if name in label or label in name:
            score = len(set(label) & set(name)) / max(len(set(name)), 1)
            if best is None or score > best[0]:
                best = (score, href)
    return best[1] if best else None


def parse_profile(html: str, url: str) -> SourceResult | None:
    text = _text(html)
    fields: dict[str, Any] = {}
    birth = _BIRTH.search(text) or _BIRTH_ISO.search(text)
    if birth:
        year, month, day = (int(part) for part in birth.groups())
        if 1900 < year < 2020 and 1 <= month <= 12 and 1 <= day <= 31:
            fields["birthday"] = f"{year:04d}-{month:02d}-{day:02d}"
    for source, field in ((_HEIGHT, "height"), (_BUST, "bust"), (_WAIST, "waist"), (_HIP, "hip")):
        match = source.search(text)
        if match:
            fields[field] = int(match.group(1))
    cup = _CUP.search(text)
    if cup:
        fields["cup"] = cup.group(1) or cup.group(2)
    pref = _PREF.search(html)
    if pref:
        fields["birthplace"] = _text(pref.group(1)).strip()
    if not fields:
        return None
    actor_id = url.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    return SourceResult(fields=fields, provider_id=actor_id, source_url=url)


async def profile(name: str, limiter: RateLimiter | None = None) -> SourceResult | None:
    limiter = limiter or RateLimiter(1.0)
    async with make_client() as client:
        # 先走一趟首页拿会话 cookie。CI 里直连搜索页拿到的是 403,
        # 大概率是没有会话 + 数据中心 IP 被 WAF 拦;首页能过的话搜索通常也能过。
        try:
            await limiter.wait()
            await get_text(client, BASE + "/")
        except SourceError:
            pass
        await limiter.wait()
        search_html = await get_text(client, SEARCH.format(query=quote(name)))
        href = _pick(search_html, name)
        if not href:
            return None
        await limiter.wait()
        page_url = f"{BASE}/{href}"
        page = await get_text(client, page_url)
    return parse_profile(page, page_url)
