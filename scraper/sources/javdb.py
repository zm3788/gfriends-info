"""JavDB 适配器: 档案(生日/身高/罩杯)、别名、头像、JavDB ID。

未实测: 本机到 javdb.com 直接超时(地区限制)。CI 侧若被墙,按 ``state/sites.json`` 熔断跳过。
结构按公开页面写: 搜索 ``/search?q=<名字>&f=actor`` 取 ``/actors/<id>``,
演员页 detail 区里 ``生日``、``身高``、``罩杯`` 三项有值才采。
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

from scraper.sources.base import RateLimiter, SourceError, SourceResult, get_text, make_client, name_matches

BASE = "https://javdb.com"
SEARCH = BASE + "/search?q={query}&f=actor"
ACTOR_HREF = re.compile(r'href="(/actors/[^"]+)"[^>]*>\s*([^<]{1,40})<')
IMAGE = re.compile(r'<img[^>]+src="(https://[^"]*c0\.javdb\.com[^"]+)"')
BIRTH = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
HEIGHT = re.compile(r"(\d{3})\s*cm")
CUP = re.compile(r"([A-K])\s*罩杯|罩杯\s*([A-K])")
ALIAS = re.compile(r"別名[:：]\s*([^<]{1,80})")


def _blocks(html: str) -> dict[str, str]:
    """演员页 detail 区块: ``<strong>生日:</strong><span class="value">1992-08-01</span>``"""
    pairs = re.findall(r"<strong>([^<]{1,12})[:：]?</strong>\s*<[^>]+>([^<]{0,80})<", html)
    return {label.strip(): value.strip() for label, value in pairs}


def parse_profile(html: str, url: str) -> SourceResult | None:
    blocks = _blocks(html)
    fields: dict[str, Any] = {}
    birth = BIRTH.search(blocks.get("生日", ""))
    if birth:
        fields["birthday"] = "-".join(birth.groups())
    height = HEIGHT.search(blocks.get("身高", ""))
    if height:
        fields["height"] = int(height.group(1))
    cup_value = blocks.get("罩杯", "")
    cup = CUP.search(cup_value) if cup_value else None
    if cup:
        fields["cup"] = cup.group(1) or cup.group(2)
    aliases: list[str] = []
    alias_block = blocks.get("別名") or blocks.get("别名") or ""
    for part in re.split(r"[,，、/]", alias_block):
        name = part.strip()
        if name:
            aliases.append(name)
    images = [url for url in IMAGE.findall(html)][:1]
    if not (fields or aliases or images):
        return None
    actor_id = url.rsplit("/", 1)[-1]
    return SourceResult(
        fields=fields,
        aliases=aliases,
        image_urls=[image.replace("/c0/", "/c0/") for image in images],
        provider_id=actor_id,
        source_url=url,
    )


async def profile(
    name: str,
    limiter: RateLimiter | None = None,
    hints: "tuple[str, ...] | list[str]" = (),
) -> SourceResult | None:
    limiter = limiter or RateLimiter(0.5)
    async with make_client() as client:
        await limiter.wait()
        search_html = await get_text(client, SEARCH.format(query=quote(name)))
        best: tuple[int, str] | None = None
        fallback: tuple[int, str] | None = None
        for href, label in ACTOR_HREF.findall(search_html):
            label = label.strip()
            matched = name_matches(label, name, hints)
            if not matched:
                continue
            if matched == name:
                best = (len(label), href)
                break
            fallback = fallback or (len(label), href)
        best = best or fallback
        if best is None:
            return None
        await limiter.wait()
        page_url = BASE + best[1]
        page = await get_text(client, page_url)
    return parse_profile(page, page_url)
