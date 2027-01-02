"""把别名字段按 ``base_name()`` 归一，清掉"图片序号"噪声。

gfriends 那边的同名文件会带图片序号（``吉高寧々-1.jpg`` … ``吉高寧々-984.jpg``），
早先适配器把**原始文件名变体**整包当别名塞进记录，于是 ``吉高寧々`` 这条记录挂了 988 个别名、
单条 22 KB，全库有 1,512 条这种"归一后等于自己 key"的假别名（2027-01-02 实测，涉及 328 条记录）。

别名本身不设条数上限（真别名越多越好），但**同一个人名字的各种图片序号写法不算别名**。

用法：

```powershell
uv run python -m tools.normalize_aliases --dry-run
uv run python -m tools.normalize_aliases
```
"""

from __future__ import annotations

import argparse
import json
from typing import Any

from scraper.models import base_name, key_of, normalize_name
from tools import actors_store


def clean_aliases(item: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """返回 ``(新记录, 删掉的条数)``；没有别名时原样返回。"""
    aliases = item.get("aliases")
    if not isinstance(aliases, list):
        return item, 0
    identity = {item.get("key"), item.get("name"), key_of(item.get("name") or "")}
    kept: list[str] = []
    for raw in aliases:
        alias = base_name(normalize_name(raw))
        if not alias or alias in identity or alias in kept:
            continue
        kept.append(alias)
    dropped = len(aliases) - len(kept)
    if not dropped:
        return item, 0
    fresh = dict(item)
    if kept:
        fresh["aliases"] = kept
    else:
        fresh.pop("aliases", None)
    return fresh, dropped


def clean(items: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    out: list[dict[str, Any]] = []
    stats = {"records": len(items), "touched": 0, "dropped": 0}
    for item in items:
        fresh, dropped = clean_aliases(item)
        if dropped:
            stats["touched"] += 1
            stats["dropped"] += dropped
        out.append(fresh)
    return out, stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tools.normalize_aliases", description="别名归一并去噪")
    parser.add_argument("--dry-run", action="store_true", help="只报数, 不写盘")
    args = parser.parse_args(argv)

    items, stats = clean(actors_store.unpack())
    if args.dry_run:
        print(json.dumps({**stats, "dry_run": True}, ensure_ascii=False, indent=2))
        return 0
    index = actors_store.pack(items)
    print(
        json.dumps(
            {
                **stats,
                "shards_written": index["shards_written"],
                "with_alias": index["stats"]["with_alias"],
                "total": index["total"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
