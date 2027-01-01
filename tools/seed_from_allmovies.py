"""从 AllMovies 分片生成 gfriends-info 的首批重点名单。

只依赖标准库；不导入任何客户端项目代码。
用法:
    python tools/seed_from_allmovies.py --allmovies <AllMovies 目录>
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

_SPLIT = re.compile(r"\s*[|｜]\s*")
_WHITESPACE = re.compile(r"\s+")
_UNCENSORED = re.compile(r"(?:\s*[(（]\s*(?:無碼|无码|uncensored)\s*[)）])+\s*$", re.IGNORECASE)
_NOISE = {
    "----",
    "???",
    "画像を拡大する",
    "<img",
    "<i",
    "img",
    "i",
    "unknown",
    "不明",
    "なし",
}


def _strip_unbalanced_brackets(name: str) -> str:
    """AllMovies 有把 ``A（B）`` 拆成 ``A（B`` / ``）`` 的脏数据，收成可用的名字。"""
    stack: list[int] = []
    for index, char in enumerate(name):
        if char in "（(":
            stack.append(index)
        elif char in "）)" and stack:
            stack.pop()
    if stack:
        return name[: stack[0]].rstrip()

    opens = sum(name.count(char) for char in "（(")
    closes = sum(name.count(char) for char in "）)")
    while closes > opens and name and name[-1] in "）)":
        name = name[:-1].rstrip()
        closes -= 1
    return name


def clean_name(value: str) -> str | None:
    name = _UNCENSORED.sub("", value.strip())
    name = _WHITESPACE.sub(" ", name).strip()
    name = _strip_unbalanced_brackets(name)
    name = name.rstrip("。、，．.")
    if not name or name in _NOISE:
        return None
    if len(name) > 60:
        return None
    if any(token in name for token in ("<", ">", "http://", "https://", "://")):
        return None
    if len(name) == 1 and name.isascii() and name.isalpha():
        return None
    if not any(ch.isalpha() for ch in name):
        return None
    return name


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--allmovies", required=True, help="包含 shard-*.json 的 AllMovies 目录")
    parser.add_argument("--out", default=None, help="输出目录，默认是仓库 data/seed")
    args = parser.parse_args()

    shard_dir = Path(args.allmovies)
    paths = sorted(shard_dir.glob("shard-*.json"))
    if not paths:
        raise SystemExit(f"没有找到分片: {shard_dir}")

    counter: Counter[str] = Counter()
    raw_strings = 0
    skipped_noise = 0
    total_items = 0

    for path in paths:
        data = json.loads(path.read_text(encoding="utf-8"))
        items = data.get("items") or []
        total_items += len(items)
        for item in items:
            for raw in item.get("actors") or []:
                if not isinstance(raw, str):
                    continue
                raw_strings += 1
                for part in _SPLIT.split(raw):
                    name = clean_name(part)
                    if name is None:
                        skipped_noise += 1
                        continue
                    counter[name] += 1

    out_dir = Path(args.out) if args.out else Path(__file__).resolve().parents[1] / "data" / "seed"
    out_dir.mkdir(parents=True, exist_ok=True)

    ordered = sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))
    (out_dir / "priority.txt").write_text(
        "".join(f"{name}\n" for name, _ in ordered),
        encoding="utf-8",
    )

    meta = {
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source": "AllMovies",
        "source_files": [path.name for path in paths],
        "total_items": total_items,
        "raw_actor_strings": raw_strings,
        "unique_names": len(ordered),
        "skipped_noise": skipped_noise,
        "sort": "frequency_desc_then_name",
        "note": "每行一个名字；同名按出现次数排序。别名可能作为独立行保留。",
    }
    (out_dir / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    print(json.dumps(meta, ensure_ascii=False))
    print("top 10:")
    for name, count in ordered[:10]:
        print(f"{count:5d}  {name}")


if __name__ == "__main__":
    main()
