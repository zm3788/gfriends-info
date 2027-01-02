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
#: 罗马字样本: 用来验"按英文/罗马字查"的站能不能命中 —— javdatabase 这类站的 slug 是罗马字,
#: 中文名永远对不上,只看主名样本会得出"这站没用"的错误结论。
SAMPLE_ROMAN = "Yua Mikami"
TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
HREF = re.compile(r'href="([^"#?]{2,120})"')
#: 详情页最多试几个: 搜索结果里头几个链接常是"排序/筛选"入口(如 `/idols/?_sort_=most_favorited`),
#: 只试第一个会得出"抽不到字段"的错误结论
DETAIL_TRIES = 5
#: 结果列表里打印多少个链接文字: 用来判断"罗马字名的词序跟数据里是否一致"
LABEL_SAMPLES = 10


@dataclass
class Candidate:
    name: str
    home: str
    search: str | None = None
    detail: str | None = None
    cookie: str | None = None
    #: WordPress 站: 直接调它自己的搜索接口,比猜 ?s= 参数可靠
    wp_json: bool = False
    #: 只认 POST 表单搜索的站(如 javbus)
    post_path: str | None = None
    #: slug 是罗马字的站: 除中文名样本,再用罗马字样本查一遍,才知道"按英文名能不能命中"
    roman: bool = False


CANDIDATES: tuple[Candidate, ...] = (
    Candidate(
        "wikidata",
        "https://www.wikidata.org/wiki/Main_Page",
        "https://www.wikidata.org/w/api.php?action=wbsearchentities&search={q}&language=ja&format=json&limit=3",
    ),
    Candidate(
        "javdatabase",
        "https://www.javdatabase.com/",
        "https://www.javdatabase.com/?s={q}",
        # 只要 `/idols/<slug>/` 这种演员页;写成 `[^"]+` 会把 `/idols/?_sort_=most_favorited`
        # 这类排序入口也算进来(2027-01-02 探针就因为只试第一个链接而抽不到任何字段)
        r'href="(https://www\.javdatabase\.com/idols/[^"?#/]+/?)"',
        wp_json=True,
        roman=True,
    ),
    Candidate("avdbs", "https://www.avdbs.com/"),
    Candidate("avbase", "https://avbase.net/", "https://avbase.net/search?q={q}", r'href="(/actress/[^"]+/?)"'),
    Candidate(
        # minnano 只在本地能用(要 Chrome TLS 指纹),CI 里是 403;这里用普通 HTTP 探针跑,
        # 就是为了把"CI 侧到底是 403 还是超时"记成事实,而不是靠印象
        "minnano",
        "https://www.minnano-av.com/",
        "https://www.minnano-av.com/search_result.php?search_scope=actress&search_word={q}",
        r'href="(actress\d+\.html)"',
    ),
    Candidate(
        "javbus",
        "https://www.javbus.com/",
        "https://www.javbus.com/searchstar/{q}",
        r'href="(/star/[A-Za-z0-9_-]+)/?"',
        cookie="age=verified; dv=1",
        post_path="/searchstar",
    ),
    Candidate(
        "av-wiki",
        "https://av-wiki.net/",
        "https://av-wiki.net/?s={q}",
        r'href="(https://av-wiki\.net/[^"?#]+)"',
        wp_json=True,
    ),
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


def links_with_labels(html: str, pattern: str) -> list[tuple[str, str]]:
    """按 ``pattern`` 找链接,并尽量带上它的链接文字: ``[(url, label), ...]``。

    链接文字是判断"这一条是不是目标本人"的唯一依据(slug 是罗马字、中文名对不上),
    所以探针必须把它打出来 —— 否则只能看到一串 URL,判断不了命中与否。
    """
    labels: dict[str, str] = {}
    order: list[str] = []
    for match in re.finditer(pattern, html):
        url = match.group(1)
        tail = html[match.end() : match.end() + 300]
        close = tail.find("</a>")
        inner = tail[:close] if close >= 0 else tail[:150]
        # href 之后可能还有 class/title 之类的属性,先跳过一个 ">";再剥掉内部标签
        inner = inner.split(">", 1)[1] if ">" in inner else ""
        label = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", inner)).strip()[:60]
        if url not in labels:
            labels[url] = label
            order.append(url)
        elif not labels[url] and label:
            labels[url] = label  # 同一个演员页出现两次(图+文),留带文字的那次
    return [(url, labels[url]) for url in order]


def _absolute(home: str, link: str) -> str:
    if link.startswith("http"):
        return link
    parsed = urlparse(home)
    return f"{parsed.scheme}://{parsed.netloc}{link}"


async def _try_details(candidate: Candidate, client, links: list[tuple[str, str]]) -> dict[str, Any]:
    """依次试前 ``DETAIL_TRIES`` 个详情页,直到有一页能抽出字段为止。

    只试第一个是不够的: 搜索页头几个链接往往是排序/筛选入口或导航,抽不出任何字段,
    而那并不代表"这个站没有三围"。
    """
    attempts: list[dict[str, Any]] = []
    report: dict[str, Any] = {}
    for index, (link, label) in enumerate(links[:DETAIL_TRIES], start=1):
        url = _absolute(candidate.home, link)
        attempt: dict[str, Any] = {"index": index, "url": url[:120], "label": label[:40]}
        try:
            page = await get_text(client, url)
        except SourceError as exc:
            attempt["error"] = str(exc)[:120]
            attempts.append(attempt)
            continue
        profile = extract_profile(page, url)
        attempt["bytes"] = len(page)
        attempt["fields"] = profile.fields if profile else {}
        attempts.append(attempt)
        if profile and profile.fields:
            report.update(
                {
                    "detail_url": url[:120],
                    "detail_label": label[:40],
                    "detail_index": index,
                    "detail_bytes": len(page),
                    "fields": profile.fields,
                    "aliases": profile.aliases,
                    "detail_attempts": attempts,
                }
            )
            return report
    report["detail_attempts"] = attempts
    return report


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


async def probe_search(
    candidate: Candidate, client, sample: str = SAMPLE, stage: str = "search"
) -> dict[str, Any]:
    report: dict[str, Any] = {"site": candidate.name, "stage": stage, "url": (candidate.search or "").format(q=quote(sample))}
    started = time.monotonic()
    try:
        body = await get_text(client, report["url"], headers=_headers(candidate))
    except SourceError as exc:
        report.update({"ok": False, "error": str(exc)[:200], "seconds": round(time.monotonic() - started, 1)})
        return report
    report["ok"] = True
    report["bytes"] = len(body)
    report["name_present"] = sample in body or quote(sample) in body
    report["paths"] = _paths(body, candidate.home)
    if candidate.name == "wikidata" and len(body) < 1200:
        try:
            report["body"] = json.loads(body)
        except ValueError:
            report["body"] = body[:800]
    if candidate.detail:
        links = links_with_labels(body, candidate.detail)
        report["detail_links"] = len(links)
        report["labels"] = [{"label": label[:40], "url": url[:120]} for url, label in links[:LABEL_SAMPLES]]
        # 样本的写了法是否出现在链接文字里: 比"页面上出现过这个词"更接近真实命中
        report["label_has_sample"] = any(sample in label for _, label in links)
        if links:
            report.update(await _try_details(candidate, client, links))
    report["seconds"] = round(time.monotonic() - started, 1)
    return report


async def probe_wp_json(candidate: Candidate, client) -> dict[str, Any]:
    """WordPress 站走自己的搜索接口,比猜 ?s= 参数可靠得多。"""
    url = f"{candidate.home.rstrip('/')}/wp-json/wp/v2/search?search={quote(SAMPLE)}&per_page=5&subtype=any"
    report: dict[str, Any] = {"site": candidate.name, "stage": "wp-json", "url": url}
    started = time.monotonic()
    try:
        body = await get_text(client, url, headers=_headers(candidate))
    except SourceError as exc:
        report.update({"ok": False, "error": str(exc)[:200], "seconds": round(time.monotonic() - started, 1)})
        return report
    report["ok"] = True
    report["bytes"] = len(body)
    try:
        items = json.loads(body)
    except ValueError:
        report["body"] = body[:200]
        items = None
    if isinstance(items, list):
        report["hits"] = len(items)
        report["items"] = [{"title": (item.get("title") or "")[:60], "url": (item.get("url") or "")[:120]} for item in items[:5]]
        if items and items[0].get("url"):
            try:
                page = await get_text(client, items[0]["url"])
            except SourceError as exc:
                report["detail_error"] = str(exc)[:160]
            else:
                profile = extract_profile(page, items[0]["url"])
                report.update(
                    {
                        "detail_bytes": len(page),
                        "fields": profile.fields if profile else {},
                        "aliases": profile.aliases if profile else [],
                    }
                )
    report["seconds"] = round(time.monotonic() - started, 1)
    return report


async def probe_post(candidate: Candidate, client, path: str) -> dict[str, Any]:
    """有些站只认 POST 搜索(表单提交),GET 返回的是空壳页。"""
    url = candidate.home.rstrip("/") + path
    report: dict[str, Any] = {"site": candidate.name, "stage": "post", "url": url}
    started = time.monotonic()
    try:
        response = await client.post(
            url,
            data={"searchtype": "1", "searchstr": SAMPLE},
            headers=_headers(candidate),
        )
    except Exception as exc:  # noqa: BLE001 - 探针要把任何失败都记下来,不能中断整轮
        report.update({"ok": False, "error": str(exc)[:200]})
        return report
    report["ok"] = response.status_code < 400
    report["status"] = response.status_code
    report["bytes"] = len(response.text)
    report["detail_links"] = len(re.findall(r'href="(/star/[A-Za-z0-9_-]+)/?"', response.text))
    report["seconds"] = round(time.monotonic() - started, 1)
    return report


async def probe(sites: list[str] | None = None) -> dict[str, Any]:
    chosen = [c for c in CANDIDATES if not sites or c.name in sites]
    results: list[dict[str, Any]] = []
    async with make_client(timeout=25.0) as client:
        for candidate in chosen:
            results.append(await probe_home(candidate, client))
            if candidate.wp_json:
                results.append(await probe_wp_json(candidate, client))
            if candidate.search:
                results.append(await probe_search(candidate, client))
                if candidate.roman:
                    results.append(await probe_search(candidate, client, sample=SAMPLE_ROMAN, stage="search-roman"))
            if candidate.post_path:
                results.append(await probe_post(candidate, client, candidate.post_path))
    return {"stage": "probe", "sample": SAMPLE, "sample_roman": SAMPLE_ROMAN, "candidates": len(chosen), "results": results}


def main(sites: list[str] | None = None) -> dict[str, Any]:
    return asyncio.run(probe(sites))
