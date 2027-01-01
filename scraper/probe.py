"""站点探针: 在 CI 上摸清候选档案站的可达性与页面结构。

本机到 minnano / javdb / wikipedia 全都不通,只有 GitHub Actions 能出去,所以"哪个站能用"
必须在 CI 里测。探针只做两件事:

1. 打搜索结果页,记录状态码、字节数、目标名字是否出现在正文(判断是验证码页还是真页面)。
2. 如果结果页里能找到详情页链接(按各站配置的正则),再打开第一个详情页,用通用标签抽取器
   看看能不能抓到 生日 / 身高 / 三围 / 罩杯。

不落盘原始 HTML(站点条款和版权都不允许),只留抽取到的字段和少量上下文片段。
"""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

from scraper.sources.base import SourceError, get_text, make_client
from scraper.sources.generic import extract_profile

#: 探针用的样本名字: 中日两种写法都试,覆盖面好且数据齐全
SAMPLES = ("三上悠亜", "篠田ゆう")


@dataclass
class Candidate:
    """一个候选站: 搜索地址模板 + 详情页链接正则。"""

    name: str
    search: str
    detail: str | None = None


CANDIDATES: tuple[Candidate, ...] = (
    Candidate("wikidata", "https://www.wikidata.org/w/api.php?action=wbsearchentities&search={q}&language=ja&format=json&limit=3"),
    Candidate("javdatabase", "https://www.javdatabase.com/?s={q}", r'href="(https://www\.javdatabase\.com/idols/[^"]+/)"'),
    Candidate("avbase", "https://avbase.net/search?q={q}", r'href="(/actress/[^"]+)"'),
    Candidate("javbus", "https://www.javbus.com/searchstar/{q}", r'href="(/star/[^"]+)"'),
    Candidate("av-wiki", "https://av-wiki.net/?s={q}", r'href="(https://av-wiki\.net/[^"]+)"'),
    Candidate("actress-dmm", "https://actress.dmm.co.jp/search/=/searchstr={q}/"),
    Candidate("javlibrary", "https://www.javlibrary.com/ja/vl_star.php?s={q}"),
)


def _shape(text: str, pattern: str, limit: int = 2, width: int = 70) -> list[str]:
    hits: list[str] = []
    for match in re.finditer(pattern, text, re.IGNORECASE):
        start = max(match.start() - 12, 0)
        hits.append(re.sub(r"\s+", " ", text[start : match.end() + width]).strip()[:110])
        if len(hits) >= limit:
            break
    return hits


async def probe_one(candidate: Candidate, sample: str) -> dict[str, Any]:
    report: dict[str, Any] = {"site": candidate.name, "sample": sample}
    started = time.monotonic()
    async with make_client(timeout=25.0) as client:
        url = candidate.search.format(q=quote(sample))
        try:
            html = await get_text(client, url)
        except SourceError as exc:
            report.update({"ok": False, "error": str(exc)[:200], "seconds": round(time.monotonic() - started, 1)})
            return report
        report["status"] = 200
        report["bytes"] = len(html)
        report["name_present"] = sample in html or quote(sample) in html
        report["looks_blocked"] = any(
            marker in html.lower()
            for marker in ("cf-challenge", "just a moment", "attention required", "captcha", "アクセスが制限")
        )
        if candidate.detail:
            links = [m.group(1) for m in re.finditer(candidate.detail, html)]
            report["detail_links"] = len(links)
            if links:
                detail_url = links[0] if links[0].startswith("http") else candidate.search.split("/")[0] + "//" + candidate.search.split("/")[2] + links[0]
                try:
                    page = await get_text(client, detail_url)
                except SourceError as exc:
                    report["detail_error"] = str(exc)[:160]
                else:
                    profile = extract_profile(page, detail_url)
                    report["detail_url"] = detail_url.rsplit("/", 2)[-2:] and detail_url
                    report["detail_bytes"] = len(page)
                    report["fields"] = {k: v for k, v in (profile.fields if profile else {}).items()}
                    report["labels"] = {
                        "birthday": _shape(page, r"(?:生年月日|誕生日|生日)[^<]{0,40}"),
                        "height": _shape(page, r"(?:身長|身高)[^<]{0,30}"),
                        "measurements": _shape(page, r"[BTW]\s*\d{2,3}\s*[\(（]?[A-K]?[\)）]?[-－/]?"),
                    }
    report["seconds"] = round(time.monotonic() - started, 1)
    return report


async def probe(sites: list[str] | None = None, samples: tuple[str, ...] = SAMPLES) -> dict[str, Any]:
    chosen = [c for c in CANDIDATES if not sites or c.name in sites]
    results: list[dict[str, Any]] = []
    for candidate in chosen:
        for sample in samples[:1]:
            results.append(await probe_one(candidate, sample))
    return {"stage": "probe", "candidates": len(chosen), "results": results}


def main(sites: list[str] | None = None) -> dict[str, Any]:
    return asyncio.run(probe(sites))
