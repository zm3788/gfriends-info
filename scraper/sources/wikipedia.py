"""Wikipedia 适配器: 简介为主,顺带生日与出生地。

走 MediaWiki API(不用爬页面): ``action=query&prop=extracts&explaintext=1``。
先查中文站,再查日文站;都没有就返回 ``None``。

关键约定: **"站点答了但没这人的条目" 和 "站点根本连不上" 必须区分开**。
前者返回 ``None``(这个人确实没资料),后者抛 ``SourceError``(交给上层熔断)。
早期版本把网络错误也 ``continue`` 掉了,结果整站被墙时每个名字都被记成"抓取失败",
数据一片空白却看不出原因。
"""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import quote

from scraper.sources.base import RateLimiter, SourceError, SourceResult, get_text, make_client

SITES = ("zh.wikipedia.org", "ja.wikipedia.org")
API = "https://{host}/w/api.php?action=query&format=json&prop=extracts&explaintext=1&redirects=1&titles={title}"
BIRTH = re.compile(r"(19\d{2}|20\d{2})[年\-](\d{1,2})[月\-](\d{1,2})")
BIRTH_PLACE = re.compile(r"出生(?:地|于)?[:：]?\s*([^\n。]{2,30})")
MAX_OVERVIEW = 600
#: 明显不是演员条目的特征词,命中就丢弃(防同名误抓)
REJECT = ("歌手", "声优", "配音员", "漫画家", "足球", "棒球", "政治家", "小説家")


def parse_extract(title: str, text: str, url: str) -> SourceResult | None:
    text = (text or "").strip()
    if len(text) < 40:
        return None
    head = text[:200]
    if sum(word in head for word in REJECT) >= 2:
        return None
    fields: dict[str, Any] = {"overview": text[:MAX_OVERVIEW].replace("\n", " ").strip()}
    birth = BIRTH.search(head)
    if birth:
        year, month, day = (int(part) for part in birth.groups())
        if 1 <= month <= 12 and 1 <= day <= 31:
            fields["birthday"] = f"{year:04d}-{month:02d}-{day:02d}"
    place = BIRTH_PLACE.search(head)
    if place:
        fields["birthplace"] = place.group(1).strip()
    return SourceResult(fields=fields, provider_id=title, source_url=url)


async def profile(
    name: str,
    limiter: RateLimiter | None = None,
    hints: "tuple[str, ...] | list[str]" = (),
) -> SourceResult | None:
    limiter = limiter or RateLimiter(1.0)
    errors: list[str] = []
    answered = False
    async with make_client() as client:
        for host in SITES:
            await limiter.wait()
            url = API.format(host=host, title=quote(name, safe=""))
            try:
                raw = await get_text(client, url)
            except SourceError as exc:
                errors.append(f"{host}: {exc}")
                continue
            answered = True
            try:
                payload = json.loads(raw)
            except ValueError:
                continue
            pages = (payload.get("query") or {}).get("pages") or {}
            for page in pages.values():
                extract = page.get("extract") if isinstance(page, dict) else None
                if not extract:
                    continue
                title = page.get("title") or name
                page_url = f"https://{host}/wiki/{quote(title.replace(' ', '_'), safe='')}"
                result = parse_extract(title, extract, page_url)
                if result:
                    return result
    if not answered and errors:
        raise SourceError("; ".join(errors)[:300])
    return None
