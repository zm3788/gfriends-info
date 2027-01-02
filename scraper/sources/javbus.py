"""JavBus 适配器: 生日、身高、罩杯、三围、别名。

站点首页是年龄验证页,直接请求会停在 ``Age Verification``。已知的通行 cookie 是
``age=verified``(再带 ``dv=1`` 表示有码版),带上之后搜索与女优页就正常返回。

结构: ``/searchstar/<名字>`` 出结果,女优页 ``/star/<id>``,资料区是
``生日: 1993-08-16``、``身高: 159cm``、``罩杯: C``、``胸圍/腰圍/臀圍``。
"""

from __future__ import annotations

import re
from urllib.parse import quote, urlparse

from scraper.sources.base import RateLimiter, SourceError, SourceResult, get_text, make_client
from scraper.sources.generic import extract_profile

BASE = "https://www.javbus.com"
SEARCH = BASE + "/searchstar/{q}"
STAR = re.compile(r'href="(/star/[A-Za-z0-9_-]+)/?"')
BLOCKED = ("age verification", "年龄验证", "年齡驗證")


def parse_star(html: str, url: str) -> SourceResult | None:
    result = extract_profile(html, url)
    star_id = url.rstrip("/").rsplit("/", 1)[-1]
    if result is None:
        return None
    result.provider_id = star_id
    result.source_url = url
    return result


async def profile(
    name: str,
    limiter: RateLimiter | None = None,
    hints: "tuple[str, ...] | list[str]" = (),
) -> SourceResult | None:
    limiter = limiter or RateLimiter(0.5)
    cookie = {"Cookie": "age=verified; dv=1", "Referer": BASE + "/"}
    async with make_client(timeout=20.0, headers=cookie) as client:
        await limiter.wait()
        search_html = await get_text(client, SEARCH.format(q=quote(name)))
        lowered = search_html.lower()
        if any(marker in lowered for marker in BLOCKED):
            raise SourceError("javbus 仍停在年龄验证页,cookie 没生效")
        links = STAR.findall(search_html)
        if not links:
            return None
        await limiter.wait()
        page_url = BASE + links[0]
        page = await get_text(client, page_url)
        if any(marker in page.lower() for marker in BLOCKED):
            raise SourceError("javbus 女优页被年龄验证拦下")
    assert urlparse(page_url).netloc in ("www.javbus.com", "javbus.com")
    return parse_star(page, page_url)
