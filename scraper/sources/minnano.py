"""Minnano 适配器: 生日、身高、三围、罩杯、出生地。

站点结构: 搜索 ``search_result.php?search_scope=actress&search_word=<名字>``,
从结果里取演员页 ``actress<ID>.html``,再按标签取值。抓不到就返回 ``None``,不猜。

2027-01-01 起改走浏览器指纹会话(``scraper.sources.browser``): 该站会掐掉
非浏览器的 TLS 指纹(普通 httpx / curl 握手直接被 RST),换 Chrome 指纹后首页、
搜索页、演员页都正常,实测能解析出 ``{"birthday": "1998-03-18", "height": 158,
"bust": 88, "waist": 59, "hip": 91, "cup": "I"}`` 这类完整字段。

注意检索是日文站口径: 假名 / 罗马字名字命中率高,中文译名基本查不到。
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

from scraper.sources import generic
from scraper.sources.base import RateLimiter, SourceError, SourceResult
from scraper.sources.browser import BrowserSession

BASE = "https://www.minnano-av.com"
SEARCH = BASE + "/search_result.php?search_scope=actress&search_word={query}"
ACTOR_LINK = re.compile(r'href="(actress\d+\.html)"[^>]*>([^<]+)<')
_HEIGHT = re.compile(r"T\s*(\d{2,3})")
_BUST = re.compile(r"B\s*(\d{2,3})")
_WAIST = re.compile(r"W\s*(\d{2,3})")
_HIP = re.compile(r"H\s*(\d{2,3})")
_CUP = re.compile(r"([A-K])カップ|カップ\s*([A-K])")
_BIRTH = re.compile(r"(\d{4})年\s*(\d{1,2})月\s*(\d{1,2})日")
_BIRTH_ISO = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})")
_PREF = re.compile(r"(?:出身地|出身)[^<]*</[^>]+>\s*<[^>]+>([^<]+)")

_session: BrowserSession | None = None


def _shared_session() -> BrowserSession:
    """一轮抓取共用同一个会话: 复用 cookie,也复用浏览器握手。"""
    global _session
    if _session is None:
        _session = BrowserSession()
    return _session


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


def _bounded(field: str, value: int) -> int | None:
    low, high = generic.LIMITS[field]
    return value if low <= value <= high else None


def parse_profile(html: str, url: str) -> SourceResult | None:
    """先走通用抽取器(带范围检查),再用本站正则补它没拿到的字段。

    本站正则单独用会出问题: 早期版本直接 ``T\\s*(\\d{2,3})`` 取身高, 在
    "メイメイ" 那页抓到 ``height=100``, 被 ``tools/validate.py`` 拦下,
    一整批数据因此没提交。所以这里所有数值都必须过 ``generic.LIMITS``。
    """
    fields: dict[str, Any] = {}
    aliases: list[str] = []
    base = generic.extract_profile(html, url)
    if base:
        fields.update(base.fields)
        aliases = list(base.aliases)

    text = _text(html)
    if "birthday" not in fields:
        birth = _BIRTH.search(text) or _BIRTH_ISO.search(text)
        if birth:
            year, month, day = (int(part) for part in birth.groups())
            if 1900 < year < 2020 and 1 <= month <= 12 and 1 <= day <= 31:
                fields["birthday"] = f"{year:04d}-{month:02d}-{day:02d}"
    for source, field in ((_HEIGHT, "height"), (_BUST, "bust"), (_WAIST, "waist"), (_HIP, "hip")):
        if field in fields:
            continue
        match = source.search(text)
        if match:
            value = _bounded(field, int(match.group(1)))
            if value is not None:
                fields[field] = value
    if "cup" not in fields:
        cup = _CUP.search(text)
        if cup:
            fields["cup"] = cup.group(1) or cup.group(2)
    if "birthplace" not in fields:
        pref = _PREF.search(html)
        if pref:
            place = _text(pref.group(1)).strip()
            if place and len(place) <= 20 and not re.search(r"\d{4}", place):
                fields["birthplace"] = place
    if not fields:
        return None
    actor_id = url.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    return SourceResult(fields=fields, aliases=aliases, provider_id=actor_id, source_url=url)


async def profile(name: str, limiter: RateLimiter | None = None) -> SourceResult | None:
    limiter = limiter or RateLimiter(1.0)
    session = _shared_session()
    await limiter.wait()
    search_html = await session.aget(SEARCH.format(query=quote(name)))
    href = _pick(search_html, name)
    if not href:
        return None
    await limiter.wait()
    page_url = f"{BASE}/{href}"
    page = await session.aget(page_url)
    return parse_profile(page, page_url)


__all__ = ["profile", "parse_profile", "SourceError"]
