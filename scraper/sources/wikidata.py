"""Wikimedia Wikidata 适配器: 生日、身高、别名、多语言名字。

优点: 结构化(claims 带属性 ID)、多语言标签齐全、不需要 key、CI 侧可达。
缺点: 覆盖率低于日文数据库,三围几乎没有。

匹配策略要小心: 搜索接口会返回一堆同名的影视条目。所以
1. 只用 ``type=item`` 的实体搜索结果;
2. 必须 ``P31`` 命中"人"(Q5),影视作品之类直接丢掉;
3. 名字要和实体的 ja/zh/en 标签或别名对得上,否则不认。
"""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import quote

from scraper.sources.base import RateLimiter, SourceError, SourceResult, get_text, make_client

API = "https://www.wikidata.org/w/api.php"
HUMAN = "Q5"
LANGS = ("ja", "zh", "en")
DATE = re.compile(r"([+-])(\d{4}-\d{2}-\d{2})")


def _search_url(name: str, lang: str, limit: int = 6) -> str:
    return (
        f"{API}?action=wbsearchentities&format=json&type=item"
        f"&language={lang}&uselang={lang}&limit={limit}&search={quote(name)}"
    )


def _entity_url(qid: str) -> str:
    return f"{API}?action=wbgetentities&format=json&ids={qid}&props=claims%7Caliases%7Clabels"


def _normal(text: str) -> str:
    return re.sub(r"[\s・·.\-_/]+", "", text).casefold()


def _claim_values(entity: dict[str, Any], prop: str) -> list[Any]:
    return [
        claim.get("mainsnak", {}).get("datavalue", {}).get("value")
        for claim in entity.get("claims", {}).get(prop, [])
        if claim.get("mainsnak", {}).get("datavalue")
    ]


def _qids(entity: dict[str, Any], prop: str) -> set[str]:
    found: set[str] = set()
    for value in _claim_values(entity, prop):
        if isinstance(value, dict) and isinstance(value.get("id"), str):
            found.add(value["id"])
    return found


def _names_of(entity: dict[str, Any]) -> set[str]:
    names: set[str] = set()
    for lang in LANGS:
        label = (entity.get("labels", {}).get(lang) or {}).get("value")
        if label:
            names.add(label)
        for alias in (entity.get("aliases", {}).get(lang) or []):
            value = alias.get("value") if isinstance(alias, dict) else None
            if value:
                names.add(value)
    return names


def parse_entity(entity: dict[str, Any], name: str) -> SourceResult | None:
    """把实体解析成记录字段;不是人、或名字对不上就返回 None。"""
    if HUMAN not in _qids(entity, "P31"):
        return None
    names = _names_of(entity)
    target = _normal(name)
    if not any(_normal(candidate) == target or target in _normal(candidate) for candidate in names):
        return None

    fields: dict[str, Any] = {}
    for value in _claim_values(entity, "P569"):
        moment = (value or {}).get("time") if isinstance(value, dict) else None
        if moment and DATE.match(moment):
            fields["birthday"] = DATE.match(moment).group(2)
            break
    for value in _claim_values(entity, "P2048"):
        amount = (value or {}).get("amount") if isinstance(value, dict) else None
        if isinstance(amount, str):
            try:
                height = int(float(amount.lstrip("+")))
            except ValueError:
                continue
            if 130 <= height <= 190:
                fields["height"] = height
            break

    aliases = sorted({candidate for candidate in names if _normal(candidate) != target})
    if not fields and not aliases:
        return None
    qid = entity.get("id")
    return SourceResult(
        fields=fields,
        aliases=aliases[:8],
        provider_id=qid,
        source_url=f"https://www.wikidata.org/wiki/{qid}" if qid else None,
    )


async def profile(
    name: str,
    limiter: RateLimiter | None = None,
    hints: "tuple[str, ...] | list[str]" = (),
) -> SourceResult | None:
    limiter = limiter or RateLimiter(2.0)
    errors: list[str] = []
    answered = False
    async with make_client(timeout=20.0) as client:
        for lang in LANGS:
            await limiter.wait()
            try:
                payload = json.loads(await get_text(client, _search_url(name, lang)))
            except (SourceError, ValueError) as exc:
                errors.append(f"{lang}: {exc}")
                continue
            answered = True
            for hit in payload.get("search") or []:
                qid = hit.get("id")
                if not isinstance(qid, str) or not qid.startswith("Q"):
                    continue
                await limiter.wait()
                try:
                    entity = (json.loads(await get_text(client, _entity_url(qid))).get("entities") or {}).get(qid) or {}
                except (SourceError, ValueError) as exc:
                    errors.append(f"{qid}: {exc}")
                    continue
                result = parse_entity(entity, name)
                if result:
                    return result
    if not answered and errors:
        raise SourceError("; ".join(errors)[:300])
    return None
