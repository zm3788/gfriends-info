"""记录级校验: 字段类型、取值范围、URL 形态、时间格式。

``tools/actors_store.check`` 只管"分片与清单对得上";这里管"每条记录本身合不合规"。
CI 与手工提交前都跑一遍: ``python tools/validate.py``。
"""

from __future__ import annotations

import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from scraper.models import CONFLICT_LIMIT, OVERVIEW_FIELDS, PROFILE_FIELDS
from tools.actors_store import DATA_DIR, DataError, check, unpack

BIRTHDAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ISO_UTC = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
CUP = re.compile(r"^[A-K]$")
GENDERS = {"female", "male", "unknown"}
NUMBER_RANGES = {
    "height": (130, 220),
    "bust": (60, 150),
    "waist": (40, 130),
    "hip": (60, 150),
}
INT_FIELDS = ("height", "bust", "waist", "hip")
STR_FIELDS = ("name", "gender", "birthday", "birthplace", "cup", "overview", "tagline", "updated_at")
LIST_FIELDS = ("aliases", "image_urls")
MAP_FIELDS = ("provider_ids", "source_urls", "field_sources")
#: 允许出现在 conflicts 里的字段: 就是有来源优先级的那些
CONFLICTABLE = {*PROFILE_FIELDS, *OVERVIEW_FIELDS}
KNOWN_FIELDS = {"key", "conflicts", *STR_FIELDS, *LIST_FIELDS, *MAP_FIELDS, *INT_FIELDS}

#: 字段名 → 允许出现在 field_sources 里的站点名
SOURCES = {"gfriends", "minnano", "javdb", "javdatabase", "avbase", "javbus", "wikidata", "wikipedia", "theporndb"}


def _err(errors: list[str], key: str, message: str) -> None:
    errors.append(f"{key}: {message}")


def validate_item(item: dict[str, Any], errors: list[str]) -> None:
    key = item.get("key")
    if not isinstance(key, str) or not key.strip():
        errors.append("<无 key>: 记录缺 key")
        return
    unknown = set(item) - KNOWN_FIELDS
    if unknown:
        _err(errors, key, f"未知字段 {sorted(unknown)}")
    name = item.get("name")
    if not isinstance(name, str) or not name.strip():
        _err(errors, key, "缺 name")
    for field in STR_FIELDS:
        value = item.get(field)
        if value is None:
            continue
        if not isinstance(value, str):
            _err(errors, key, f"{field} 不是字符串")
        elif value == "":
            _err(errors, key, f"{field} 不应写空串(空字段应省略)")
    for field in INT_FIELDS:
        value = item.get(field)
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, int):
            _err(errors, key, f"{field} 不是整数")
            continue
        low, high = NUMBER_RANGES[field]
        if not low <= value <= high:
            _err(errors, key, f"{field}={value} 超出 {low}-{high}")
    cup = item.get("cup")
    if isinstance(cup, str) and not CUP.match(cup):
        _err(errors, key, f"cup={cup} 不是 A-K")
    gender = item.get("gender")
    if isinstance(gender, str) and gender not in GENDERS:
        _err(errors, key, f"gender={gender} 不在 {sorted(GENDERS)}")
    birthday = item.get("birthday")
    if isinstance(birthday, str):
        if not BIRTHDAY.match(birthday):
            _err(errors, key, f"birthday={birthday} 不是 YYYY-MM-DD")
        else:
            try:
                datetime.strptime(birthday, "%Y-%m-%d")
            except ValueError:
                _err(errors, key, f"birthday={birthday} 不是合法日期")
    updated = item.get("updated_at")
    if isinstance(updated, str) and not ISO_UTC.match(updated):
        _err(errors, key, f"updated_at={updated} 不是 UTC ISO 秒级格式")
    for field in LIST_FIELDS:
        value = item.get(field)
        if value is None:
            continue
        if not isinstance(value, list) or not all(isinstance(part, str) and part for part in value):
            _err(errors, key, f"{field} 必须是非空字符串数组")
        elif len(set(value)) != len(value):
            _err(errors, key, f"{field} 内有重复项")
    if isinstance(item.get("aliases"), list) and item.get("name") in item["aliases"]:
        _err(errors, key, "aliases 不应包含 name 本身")
    images = item.get("image_urls")
    if isinstance(images, list):
        for url in images:
            if not url.startswith("https://"):
                _err(errors, key, f"image_urls 里有非 https 地址: {url[:60]}")
    for field in MAP_FIELDS:
        value = item.get(field)
        if value is None:
            continue
        if not isinstance(value, dict):
            _err(errors, key, f"{field} 必须是对象")
            continue
        for site, raw in value.items():
            if not isinstance(raw, str) or not raw:
                _err(errors, key, f"{field}.{site} 必须是非空字符串")
        if field == "field_sources":
            for field_name, site in value.items():
                if site not in SOURCES:
                    _err(errors, key, f"field_sources.{field_name}={site} 不是已知来源")
    _validate_conflicts(item, errors, key)


def _validate_conflicts(item: dict[str, Any], errors: list[str], key: str) -> None:
    """``conflicts``: 字段 → 最多 3 条 ``{"source", "value"}``, 且不许和当前值重复。"""
    conflicts = item.get("conflicts")
    if conflicts is None:
        return
    if not isinstance(conflicts, dict) or not conflicts:
        _err(errors, key, "conflicts 必须是非空对象(没有冲突就省略该字段)")
        return
    for field, entries in conflicts.items():
        if field not in CONFLICTABLE:
            _err(errors, key, f"conflicts.{field} 不在可冲突字段集里")
            continue
        if not isinstance(entries, list) or not entries:
            _err(errors, key, f"conflicts.{field} 必须是非空数组")
            continue
        if len(entries) > CONFLICT_LIMIT:
            _err(errors, key, f"conflicts.{field} 超过 {CONFLICT_LIMIT} 条")
        for entry in entries:
            if not isinstance(entry, dict) or set(entry) != {"source", "value"}:
                _err(errors, key, f"conflicts.{field} 的条目只能有 source/value")
                continue
            if entry["source"] not in SOURCES:
                _err(errors, key, f"conflicts.{field}.source={entry['source']} 不是已知来源")
            expected = int if field in INT_FIELDS else str
            if isinstance(entry["value"], bool) or not isinstance(entry["value"], expected):
                _err(errors, key, f"conflicts.{field} 的 value 类型应为 {expected.__name__}")
            if entry["value"] == item.get(field):
                _err(errors, key, f"conflicts.{field} 里有一条与当前值相同(陈旧冲突,应清掉)")


def validate(data_dir: Path = DATA_DIR) -> dict[str, Any]:
    summary = check(data_dir)
    items = unpack(data_dir)
    errors: list[str] = []
    for item in items:
        validate_item(item, errors)
        if len(errors) > 200:
            break
    if errors:
        raise DataError("记录校验失败:\n" + "\n".join(errors[:200]))
    summary["records_ok"] = len(items)
    return summary


def main() -> int:
    try:
        summary = validate()
    except DataError as exc:
        print(f"校验失败: {exc}", file=sys.stderr)
        return 1
    print(
        "校验通过: {total} 条 / {shards} 片 / {bytes} 字节 / 有档案 {wp} / 有头像 {wa} / 有别名 {wal}".format(
            total=summary["total"],
            shards=summary["shards"],
            bytes=summary["bytes"],
            wp=summary["stats"].get("with_profile", 0),
            wa=summary["stats"].get("with_avatar", 0),
            wal=summary["stats"].get("with_alias", 0),
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
