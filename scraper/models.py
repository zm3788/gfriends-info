"""记录构造与合并规则: key 生成、别名并集、字段来源优先级、跨源冲突。

字段优先级见 README §5.3。合并只做"数据层"的事: 谁的来源更权威就用谁的值,
同优先级允许更新; 低优先级永远不覆盖高优先级,除非该字段原本为空。

两个附加约定:

- **跨源冲突要留痕**: 不同来源给同一字段不同值时, 胜者进正式字段, 输家写进 ``conflicts``
  (字段 → 最多 3 个 ``{"source", "value"}``)。同一来源自己改了值不算冲突 —— 那是更新。
- **``updated_at`` 只在内容真的变了才刷新**: 一轮抓取什么都没抓到, 记录的时间戳不该往前跳,
  否则"多久没更新"这个信息就废了。``field_sources`` 变化(换了更权威的来源给同一个值)不算内容变化。
"""

from __future__ import annotations

import json
import re
import unicodedata
from datetime import UTC, datetime
from typing import Any

#: 数值/档案字段: 从高到低。日文专业库在三围上更可信,wikidata/wikipedia 排在后面。
PROFILE_PRIORITY = ("minnano", "javdb", "javdatabase", "avbase", "javbus", "wikidata", "wikipedia", "theporndb")
#: 简介类字段
OVERVIEW_PRIORITY = ("wikipedia", "theporndb", "javdb", "avbase", "wikidata", "javdatabase")
#: 头像
IMAGE_PRIORITY = ("gfriends", "javdb", "theporndb", "avbase", "javbus", "wikidata")

PROFILE_FIELDS = ("birthday", "birthplace", "height", "bust", "waist", "hip", "cup")
OVERVIEW_FIELDS = ("overview", "tagline")

_PRIORITY_OF: dict[str, tuple[str, ...]] = {
    **{field: PROFILE_PRIORITY for field in PROFILE_FIELDS},
    **{field: OVERVIEW_PRIORITY for field in OVERVIEW_FIELDS},
    "image_urls": IMAGE_PRIORITY,
}

#: 每个字段最多留几条冲突备查
CONFLICT_LIMIT = 3
#: 不计入"内容变化"判定的元数据字段
_META_FIELDS = ("updated_at", "field_sources")

#: 只把"明确带分隔符 + 编号"的文件名当图片序号: gfriends 里 1,544 个这样的名字
#: (``桐谷まつり-131.jpg``)。没有分隔符的尾数(``Misaki19``、``ラブデジ9``)可能是真名或系列名,
#: 不剥,避免把不同的人合并成一个 key。
_NUMERIC_SUFFIX = re.compile(r"[-_－]\d{1,3}$")
_AI_FIX = re.compile(r"^ai[-_]?fix[-_ ]?", re.IGNORECASE)
_SPACES = re.compile(r"\s+")

#: 字段取值口径: 与 ``tools/validate.py`` 同源(那边从这里 import), 写入端与校验端不会各说一套。
BIRTHDAY_RE = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")
CUP_RE = re.compile(r"^[A-K]$")
GENDERS = frozenset({"female", "male", "unknown"})
NUMBER_RANGES: dict[str, tuple[int, int]] = {
    "height": (130, 220),
    "bust": (60, 150),
    "waist": (40, 130),
    "hip": (60, 150),
}
INT_FIELDS = ("height", "bust", "waist", "hip")
_CM = re.compile(r"^(\d{1,3})\s*(?:cm|CM|厘米)?$")


def now_utc() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def normalize_name(raw: str) -> str:
    """展示名归一: NFKC、去首尾空白、压缩连续空白。只用于展示与匹配,不改写用字。"""
    text = unicodedata.normalize("NFKC", raw or "")
    return _SPACES.sub(" ", text).strip()


def base_name(raw: str) -> str:
    """把 gfriends 的文件名变体收回基本名: 去 ``AI-Fix-`` 前缀与尾随 ``-数字``。

    ``上原亜衣-1.jpg`` 与 ``上原亜衣.jpg`` 是同一个人的多张图;编号只表示图片序号。
    """
    name = normalize_name(raw)
    name = _AI_FIX.sub("", name)
    stripped = _NUMERIC_SUFFIX.sub("", name).strip()
    return stripped or name


def key_of(raw: str) -> str:
    """稳定键: 基本名。生成后不再改;改名只更新 ``name`` / ``aliases``。"""
    return base_name(raw)


def clean_field(field: str, value: Any) -> Any | None:
    """按 ``validate`` 的口径清洗单个字段值, 不合规返回 ``None``(调用方据此丢字段)。

    为什么要前移到写入端: 站点偶尔会给出 ``birthday=1901-00-00``(只有年份、日月为 0)、
    ``height=300`` 这种值, 校验端只能把它们判成非法然后让整轮失败 —— 一轮抓到的数据
    全白跑。这里把"能不能入库"的判定放在构造记录的时候, 脏值一开始就进不来。

    宽容度以"能确定含义"为界: ``1990-5-6`` 补零成 ``1990-05-06``、``160cm`` 认成 ``160``
    都收; 认不出合法日期/数值的整条丢掉,不做猜测。
    """
    if field == "birthday":
        if not isinstance(value, str):
            return None
        matched = BIRTHDAY_RE.match(value.strip())
        if not matched:
            return None
        year, month, day = matched.groups()
        text = f"{year}-{int(month):02d}-{int(day):02d}"
        try:
            datetime.strptime(text, "%Y-%m-%d")
        except ValueError:
            return None
        return text
    if field in INT_FIELDS:
        if isinstance(value, bool):
            return None
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        if isinstance(value, str):
            matched = _CM.match(value.strip())
            if not matched:
                return None
            value = int(matched.group(1))
        if not isinstance(value, int):
            return None
        low, high = NUMBER_RANGES[field]
        return value if low <= value <= high else None
    if field == "cup":
        if not isinstance(value, str):
            return None
        text = value.strip().upper()
        return text if CUP_RE.match(text) else None
    if field == "gender":
        return value.strip().lower() if isinstance(value, str) and value.strip().lower() in GENDERS else None
    return value


def make_record(
    name: str,
    source: str,
    *,
    fields: dict[str, Any] | None = None,
    aliases: list[str] | None = None,
    image_urls: list[str] | None = None,
    provider_id: str | None = None,
    source_url: str | None = None,
    dropped: list[str] | None = None,
) -> dict[str, Any]:
    """从单个来源结果构造一条记录;空字段一律省略,不写 null。

    ``dropped`` 传一个列表进来就顺手把"被清洗掉的脏值"记成 ``"字段=值"`` 字符串,
    供整轮统计(``stats["dropped_values"]``)与 CI 摘要用。
    """
    display = normalize_name(name)
    record: dict[str, Any] = {"key": key_of(display), "name": display}
    if aliases:
        # 先收回基本名: gfriends 的同名文件会带图片序号(``某甲-131.jpg``),那不是别名。
        # 别名条数不设上限,但"归一后等于自己"的写法一律不留。
        cleaned = [base_name(normalize_name(alias)) for alias in aliases]
        record["aliases"] = [alias for alias in dict.fromkeys(cleaned) if alias and alias != display and alias != record["key"]]
    if image_urls:
        record["image_urls"] = list(dict.fromkeys(image_urls))
    for field, value in (fields or {}).items():
        if value in (None, "", 0):
            continue
        value = clean_field(field, value)
        if value is None:
            if dropped is not None:
                dropped.append(f"{field}={fields.get(field)!r}")
            continue
        record[field] = value
    if provider_id:
        record["provider_ids"] = {source: provider_id}
    if source_url:
        record["source_urls"] = {source: source_url}
    sources = {field: source for field in record if field in _PRIORITY_OF}
    if record.get("aliases"):
        sources["aliases"] = source
    if sources:
        record["field_sources"] = sources
    record["updated_at"] = now_utc()
    return record


def _signature(record: dict[str, Any]) -> str:
    """内容指纹: 去掉时间戳与来源标注, 用来判断这次合并有没有真的改到数据。"""
    body = {k: v for k, v in record.items() if k not in _META_FIELDS}
    return json.dumps(body, ensure_ascii=False, sort_keys=True)


def _note_conflict(bucket: dict[str, list[dict[str, Any]]], field: str, source: str | None, value: Any) -> None:
    """记一条"某来源对同一字段给了另一个值"。来源不明的值没法归咎,不记。"""
    if not source:
        return
    entries = bucket.setdefault(field, [])
    entry = {"source": source, "value": value}
    if entry not in entries:
        entries.append(entry)


def _clean_conflicts(raw: Any, merged: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """丢掉已经和当前值一致的陈旧条目, 每字段最多留 ``CONFLICT_LIMIT`` 条。"""
    if not isinstance(raw, dict):
        return {}
    cleaned: dict[str, list[dict[str, Any]]] = {}
    for field, entries in raw.items():
        if field not in _PRIORITY_OF or not isinstance(entries, list):
            continue
        kept = [
            {"source": e["source"], "value": e["value"]}
            for e in entries
            if isinstance(e, dict) and "source" in e and "value" in e and e["value"] != merged.get(field)
        ]
        if kept:
            cleaned[field] = kept[:CONFLICT_LIMIT]
    return cleaned


def _rank(field: str, source: str | None) -> int:
    order = _PRIORITY_OF.get(field, ())
    if source in order:
        return order.index(source)
    return len(order)  # 未知来源视为最低


def merge(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """把 ``new`` 合进 ``old``: 标量按来源优先级,别名/头像取并集,id/URL 按站点并集。"""
    merged = dict(old)
    conflicts: dict[str, list[dict[str, Any]]] = {
        field: list(entries) for field, entries in (old.get("conflicts") or {}).items() if isinstance(entries, list)
    }
    old_sources = dict(old.get("field_sources") or {})
    new_sources = dict(new.get("field_sources") or {})
    sources = dict(old_sources)

    for field, value in new.items():
        if field in {"key", "name", "updated_at", "aliases", "image_urls", "provider_ids", "source_urls", "field_sources"}:
            continue
        if value in (None, "", 0):
            continue
        current = merged.get(field)
        incoming_source = new_sources.get(field)
        current_source = old_sources.get(field)
        if current in (None, "", 0):
            merged[field] = value
            if incoming_source:
                sources[field] = incoming_source
        elif field in _PRIORITY_OF:
            if value == current:
                # 值一样, 只可能换成更权威的来源
                if incoming_source and incoming_source != current_source and _rank(field, incoming_source) < _rank(
                    field, current_source
                ):
                    sources[field] = incoming_source
            elif incoming_source == current_source:
                # 同一个源自己改了值: 正常更新, 不是冲突
                merged[field] = value
            elif _rank(field, incoming_source) <= _rank(field, current_source):
                merged[field] = value
                if incoming_source:
                    sources[field] = incoming_source
                _note_conflict(conflicts, field, current_source, current)
            else:
                _note_conflict(conflicts, field, incoming_source, value)
        # 其余未知字段不覆盖已有值

    for field in ("aliases", "image_urls"):
        values = list(merged.get(field) or [])
        for value in new.get(field) or []:
            if value and value not in values:
                values.append(value)
        if values:
            merged[field] = values[:8] if field == "image_urls" else values
        if new.get(field) and field in new_sources:
            sources[field] = sources.get(field) or new_sources[field]

    for field in ("provider_ids", "source_urls"):
        merged_map = dict(merged.get(field) or {})
        for site, value in (new.get(field) or {}).items():
            if value and not merged_map.get(site):
                merged_map[site] = value
        if merged_map:
            merged[field] = merged_map

    if merged.get("name") and merged["name"] != new.get("name") and new.get("name"):
        aliases = list(merged.get("aliases") or [])
        if new["name"] not in aliases and new["name"] != merged["name"]:
            aliases.append(new["name"])
        merged["aliases"] = aliases

    # 展示名偏好"与 key 一致"的写法: 旧记录名字带编号后缀时,本轮的规范名可以直接接管,
    # 旧名字退进别名。反过来(旧名已规范、新名带后缀)不改。
    if new.get("name") == merged.get("key") and merged.get("name") != merged.get("key"):
        old_name = merged.get("name")
        merged["name"] = new["name"]
        merged["aliases"] = [alias for alias in merged.get("aliases") or [] if alias != new["name"]]
        if old_name and old_name not in merged["aliases"]:
            merged["aliases"].append(old_name)

    merged["field_sources"] = sources

    kept = _clean_conflicts(conflicts, merged)
    if kept:
        merged["conflicts"] = kept
    else:
        merged.pop("conflicts", None)

    # 只在内容真的变了才刷新时间戳: 空跑一轮不该让"多久没更新"失真
    if _signature({k: v for k, v in old.items() if k != "conflicts"}) != _signature(
        {k: v for k, v in merged.items() if k != "conflicts"}
    ) or kept != _clean_conflicts(old.get("conflicts"), merged):
        merged["updated_at"] = new.get("updated_at") or now_utc()
    else:
        merged["updated_at"] = old.get("updated_at") or new.get("updated_at") or now_utc()
    return merged
