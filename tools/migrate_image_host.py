"""把 ``image_urls`` 的域名从 jsDelivr 迁到 raw GitHub(2027-01-02 的口径变更)。

只改域名前缀,路径与文件名一个字节都不动 —— 两个地址指向同一批文件,不存在"翻译不了"的情况。
``source_urls`` 里存的是仓库页面,不受影响。迁完重算 bytes / sha256 / stats,``updated_at`` 会刷新。

    python -m tools.migrate_image_host --dry-run   # 先看要改多少条
    python -m tools.migrate_image_host            # 落盘(自动重算清单)

幂等: 已经是 raw 的记录会被跳过,重复跑不会产生 diff。
"""

from __future__ import annotations

import argparse
import json
from typing import Any

from tools.actors_store import DATA_DIR, pack, unpack

#: 旧域名前缀(带 ``@master`` 分支引用)
OLD_PREFIX = "https://cdn.jsdelivr.net/gh/gfriends/gfriends@master/Content/"
#: 新域名前缀
NEW_PREFIX = "https://raw.githubusercontent.com/gfriends/gfriends/master/Content/"


def migrate(items: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int, int]:
    """返回 (改后的记录, 改动条数, 改动 URL 数);不改原对象。"""
    changed_items = 0
    changed_urls = 0
    result: list[dict[str, Any]] = []
    for item in items:
        urls = item.get("image_urls") or []
        if not isinstance(urls, list) or not any(str(url).startswith(OLD_PREFIX) for url in urls):
            result.append(item)
            continue
        fresh = [NEW_PREFIX + str(url)[len(OLD_PREFIX):] if str(url).startswith(OLD_PREFIX) else url for url in urls]
        # 换域名后可能出现重复(同一张图的两种写法),去重但保序
        fresh = list(dict.fromkeys(fresh))
        changed_items += 1
        changed_urls += sum(1 for url in urls if str(url).startswith(OLD_PREFIX))
        item = {**item, "image_urls": fresh}
        result.append(item)
    return result, changed_items, changed_urls


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="把 image_urls 的域名迁到 raw GitHub")
    parser.add_argument("--dry-run", action="store_true", help="只报告，不落盘")
    parser.add_argument("--data-dir", default=str(DATA_DIR), help="数据目录（默认 data/Actors）")
    args = parser.parse_args(argv)

    from pathlib import Path

    data_dir = Path(args.data_dir)
    items = unpack(data_dir)
    migrated, changed_items, changed_urls = migrate(items)
    report = {
        "total": len(items),
        "changed_items": changed_items,
        "changed_urls": changed_urls,
        "dry_run": bool(args.dry_run),
    }
    if args.dry_run or changed_items == 0:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    index = pack(migrated, data_dir=data_dir)
    report.update({"bytes": sum(entry["bytes"] for entry in index["shards"]), "stats": index["stats"]})
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
