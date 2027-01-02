"""把 ``state/actors.json`` 的键从展示名迁移到数据 ``key``，顺手瘦身与清孤儿。

背景：状态原先用展示名做键。记录改名或并入别的 key 之后，状态里就留下一条永远对不上
数据的孤儿（2027-01-02 实测 15,457 条里 219 条）；同时每条还写 ``fields_hash`` /
``last_ok``，全仓没有任何地方读它们，白占体积（3.15 MB）。

用法：

```powershell
uv run python -m tools.migrate_state_keys --dry-run   # 只看会改什么
uv run python -m tools.migrate_state_keys             # 写回 state/actors.json
```

迁移规则：

- 旧键 → ``key_of(旧键)``（与数据里的分片键同一套算法）；
- 撞到同一个 key 的多条状态合并，保留 ``last_attempt`` 最新的那条；
- 只留真正被读的三个字段：``last_attempt`` / ``fail_streak`` / ``next_due``；
- 数据与种子名单里都没有的键直接丢掉。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from scraper.models import key_of
from tools import actors_store

KEEP_FIELDS = ("last_attempt", "fail_streak", "next_due")


def _slim(entry: dict[str, Any]) -> dict[str, Any]:
    return {field: entry[field] for field in KEEP_FIELDS if field in entry}


def migrate(actors: dict[str, dict[str, Any]], valid_keys: set[str]) -> tuple[dict[str, dict[str, Any]], dict[str, int]]:
    """返回 ``(新状态, 统计)``；纯函数，方便单测。"""
    migrated: dict[str, dict[str, Any]] = {}
    stats = {"before": len(actors), "merged": 0, "dropped": 0, "renamed": 0}
    for old_key, entry in actors.items():
        new_key = key_of(old_key)
        if new_key != old_key:
            stats["renamed"] += 1
        if new_key not in valid_keys:
            stats["dropped"] += 1
            continue
        slim = _slim(entry or {})
        existing = migrated.get(new_key)
        if existing is None:
            migrated[new_key] = slim
            continue
        stats["merged"] += 1
        # 同一个人的两条状态：留最近试过的那条，字段取并集里"更有信息"的
        if (slim.get("last_attempt") or "") > (existing.get("last_attempt") or ""):
            migrated[new_key] = {**existing, **slim}
    stats["after"] = len(migrated)
    return migrated, stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tools.migrate_state_keys", description="state 键迁移")
    parser.add_argument("--dry-run", action="store_true", help="只打印结果, 不写盘")
    parser.add_argument("--state", type=Path, default=None, help="actors.json 路径(默认 state/actors.json)")
    args = parser.parse_args(argv)

    path = args.state or (actors_store.STATE_DIR / "actors.json")
    doc = json.loads(path.read_text(encoding="utf-8"))
    actors: dict[str, dict[str, Any]] = doc.setdefault("actors", {})

    try:
        data_keys = {item["key"] for item in actors_store.unpack()}
    except actors_store.DataError as exc:
        print(f"数据不可用, 拒绝迁移: {exc}", file=sys.stderr)
        return 1
    from scraper.aggregate import load_names

    valid = data_keys | {key_of(name) for name in load_names()}

    migrated, stats = migrate(actors, valid)
    report = {
        "path": str(path),
        "bytes_before": path.stat().st_size if path.exists() else 0,
        "stats": stats,
    }
    if args.dry_run:
        print(json.dumps({**report, "dry_run": True}, ensure_ascii=False, indent=2))
        return 0

    doc["actors"] = migrated
    text = json.dumps(doc, ensure_ascii=False, indent=2) + "\n"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)
    report["bytes_after"] = path.stat().st_size
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
