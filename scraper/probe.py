"""站点探针: 在 CI 上摸清候选档案站的可达性与真实 URL 结构。

本机到这些站全不通,只有 GitHub Actions 能出去,所以"哪个站能用、路径长什么样"必须在 CI 里测。
第一版探针猜的搜索路径全部落空(200 但页面里没有目标链接),所以改成先看首页的真实链接路径。

探针只输出结构信息,不落原始 HTML:

1. 首页: 状态码、字节数、``<title>``、前若干条站内链接路径。
2. 搜索结果页: 状态码、字节数、目标名字是否出现、是否像验证码页、命中多少详情页链接。
3. 有详情页链接时打开第一个,用通用抽取器试抓 生日/身长/三围/杯。

wikidata 这类小 JSON 接口直接把响应体带上(几百字节),不然看不出它到底返回了什么。
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, urlparse

from scraper.sources.base import SourceError, get_text, make_client
from scraper.sources.generic import extract_profile

SAMPLE = "三上悠亜"
TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
HREF = re.compile(r'href="([^"#?]{2,120})"')


@dataclass
class Candidate:
    name: str
    home: str
    search: str | None = None
    detail: str | None = None
    cookie: str | None = None


CANDIDATES: tuple[Candidate, ...] = (
    Candidate(
        "wikidata",
        "https://www.wikidata.org/wiki/Main_Page",
        "https://www.wikidata.org/w/api.php?action=wbsearchentities&search={q}&language=ja&format=json&limit=3",
    ),
    Candidate("javdatabase", "https://www.javdatabase.com/", "https://www.javdatabase.com/?s={q}",
              r'href="(https://www\.javdatabase\.com/idols/[^"]+/?)"'),
    Candidate("avdbs", "https://www.avdbs.com/"),
    Candidate("avbase", "https://avbase.net/", "https://avbase.net/search?q={q}", r'href="(/actress/[^"]+/?)"'),
    Candidate(
        "javbus",
        "https://www.javbus.com/",
        "https://www.javbus.com/searchstar/{q}",
        r'href="(/star/[A-Za-z0-9_-]+)/?"',
        cookie="age=verified; dv=1",
    ),
    Candidate("av-wiki", "https://av-wiki.net/", "https://av-wiki.net/?s={q}", r'href="(https://av-wiki\.net/[^"?#]+)"'),
    Candidate("jav321", "https://www.jav321.com/"),
    Candidate("dmm", "https://www.dmm.co.jp/"),
)


def _paths(html: str, home: str, limit: int = 15) -> list[str]:
    """站内链接样本: 绝对地址取 path,相对地址原样保留 —— 用来发现真实的搜索/详情路径。"""
    host = urlparse(home).netloc
    seen: list[str] = []
    for match in HREF.finditer(html):
        link = match.group(1)
        if link.startswith("http"):
            if host not in link:
                continue
            link = urlparse(link).path
        if link in seen or not link:
            continue
        seen.append(link[:80])
        if len(seen) >= limit:
            break
    return seen


def _headers(candidate: Candidate) -> dict[str, str] | None:
    return {"Cookie": candidate.cookie} if candidate.cookie else None


async def probe_home(candidate: Candidate, client) -> dict[str, Any]:
    report: dict[str, Any] = {"site": candidate.name, "stage": "home", "url": candidate.home}
    started = time.monotonic()
    try:
        html = await get_text(client, candidate.home, headers=_headers(candidate))
    except SourceError as exc:
        report.update({"ok": False, "error": str(exc)[:200], "seconds": round(time.monotonic() - started, 1)})
        return report
    title = TITLE.search(html)
    report.update(
        {
            "ok": True,
            "bytes": len(html),
            "title": title.group(1).strip()[:80] if title else None,
            "paths": _paths(html, candidate.home),
            "looks_blocked": any(
                marker in html.lower() for marker in ("just a moment", "attention required", "cf-challenge")
            ),
        }
    )
    report["seconds"] = round(time.monotonic() - started, 1)
    return report


async def probe_search(candidate: Candidate, client) -> dict[str, Any]:
    report: dict[str, Any] = {"site": candidate.name, "stage": "search", "url": (candidate.search or "").format(q=quote(SAMPLE))}
    started = time.monotonic()
    try:
        body = await get_text(client, report["url"], headers=_headers(candidate))
    except SourceError as exc:
        report.update({"ok": False, "error": str(exc)[:200], "seconds": round(time.monotonic() - started, 1)})
        return report
    report["ok"] = True
    report["bytes"] = len(body)
    report["name_present"] = SAMPLE in body or quote(SAMPLE) in body
    report["paths"] = _paths(body, candidate.home)
    if candidate.name == "wikidata" and len(body) < 1200:
        try:
            report["body"] = json.loads(body)
        except ValueError:
            report["body"] = body[:800]
    if candidate.detail:
        links = [m.group(1) for m in re.finditer(candidate.detail, body)]
        report["detail_links"] = len(links)
        if links:
            link = links[0]
            parsed = urlparse(candidate.home)
            detail_url = link if link.startswith("http") else f"{parsed.scheme}://{parsed.netloc}{link}"
            try:
                page = await get_text(client, detail_url)
            except SourceError as exc:
                report["detail_error"] = str(exc)[:160]
            else:
                profile = extract_profile(page, detail_url)
                report.update(
                    {
                        "detail_url": detail_url[:120],
                        "detail_bytes": len(page),
                        "fields": profile.fields if profile else {},
                        "aliases": profile.aliases if profile else [],
                    }
                )
    report["seconds"] = round(time.monotonic() - started, 1)
    return report


async def probe(sites: list[str] | None = None) -> dict[str, Any]:
    chosen = [c for c in CANDIDATES if not sites or c.name in sites]
    results: list[dict[str, Any]] = []
    async with make_client(timeout=25.0) as client:
        for candidate in chosen:
            results.append(await probe_home(candidate, client))
            if candidate.search:
                results.append(await probe_search(candidate, client))
    return {"stage": "probe", "sample": SAMPLE, "candidates": len(chosen), "results": results}


def main(sites: list[str] | None = None) -> dict[str, Any]:
    return asyncio.run(probe(sites))
