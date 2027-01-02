"""把 README / TODO / 数据格式说明里的数值同步到 `data/Actors/` 的当前实测口径。

数据每更新一轮（本地补档案、CI 抓取、手动 pack），文档里的条数、逐字段条数与填充率、字节数、
字节范围、gzip 合计、`stats` 就会过期。这个脚本读 `index.json` 与分片现算，再按固定锚点替换
三份文档里的数字，供批处理脚本与 workflow 在提交前调用。

用法：

    python -m tools.sync_readme_stats          # 同步，打印改了哪些文件
    python -m tools.sync_readme_stats --check  # 只检查，文档已过期时退出码 1

设计约束：

- 只改数字与日期，不改叙述文字；锚点写死在下面的正则里，某条锚点匹配不到会明确报出来
  （文档被大改过时应该看到这个告警，而不是静默跳过）。
- 不做格式化/排版，避免把人工整理过的表格结构改坏。
- 数据当前状态只写在 README §5.2（字段定义与当前状态）与 §5.4（数据规模）两处，
  叙述里不要再手写条数，改到这里加锚点。
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]

DOC_TARGETS = ("README.md", "TODO.md", "data/Actors/README.md")

#: README §5.2 字段表的行顺序；每行都按「字段 → 条数 → 填充率」替换
FIELD_ROWS = (
    "key",
    "name",
    "aliases",
    "gender",
    "birthday",
    "birthplace",
    "height",
    "bust",
    "waist",
    "hip",
    "cup",
    "overview",
    "tagline",
    "image_urls",
    "provider_ids",
    "source_urls",
    "field_sources",
    "updated_at",
)


def _fmt(value: int) -> str:
    return f"{value:,}"


def _mib(value: int) -> str:
    return f"{value / 1048576:.1f}"


def _pct(part: int, whole: int) -> str:
    return f"{part * 100 / whole:.1f}" if whole else "0.0"


def _today() -> str:
    """文档里写的实测日期，固定按北京时间算。

    Actions runner 是 UTC，直接用系统日期会在北京时间早上 8 点前写成「前一天」。中国没有夏令时，
    所以取不到 tzdata 时退回固定 +08:00（Windows 上常见 `zoneinfo` 缺 `tzdata` 的情况）。
    """
    try:
        tz = ZoneInfo("Asia/Shanghai")
    except Exception:  # noqa: BLE001 - 缺 tzdata 时按固定偏移处理
        tz = timezone(timedelta(hours=8))
    return datetime.now(tz).date().isoformat()


def _filled(value: object) -> bool:
    """空字段省略是数据约定，所以只有非空值才算「填了」。"""
    return value not in (None, "", [], {})


def measure(root: Path) -> dict[str, object]:
    """读盘算出文档需要的全部数值。"""
    data = root / "data" / "Actors"
    index_path = data / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8"))
    shards = index["shards"]
    total = int(index["total"])

    raw_total = 0
    gzip_total = 0
    field_counts = dict.fromkeys(FIELD_ROWS, 0)
    for item in shards:
        raw = (data / item["name"]).read_bytes()
        raw_total += len(raw)
        gzip_total += len(gzip.compress(raw, 6))
        for actor in json.loads(raw.decode("utf-8"))["items"]:
            for name in FIELD_ROWS:
                if _filled(actor.get(name)):
                    field_counts[name] += 1

    counts = [item["count"] for item in shards]
    sizes = [item["bytes"] for item in shards]
    stats = index["stats"]
    with_profile = int(stats["with_profile"])

    return {
        "total": total,
        "shard_count": int(index["shard_count"]),
        "with_profile": with_profile,
        "with_avatar": int(stats["with_avatar"]),
        "with_alias": int(stats["with_alias"]),
        # 老清单可能还没有这个键(统计口径新增), 缺就当 0
        "with_conflict": int(stats.get("with_conflict", 0)),
        "updated_at": index["updated_at"],
        "index_bytes": index_path.stat().st_size,
        "raw_total": raw_total,
        "gzip_total": gzip_total,
        "mib": _mib(raw_total),
        "gzip_mib": _mib(gzip_total),
        "count_min": min(counts),
        "count_max": max(counts),
        "size_min": min(sizes),
        "size_max": max(sizes),
        "kib_min": sizes and round(min(sizes) / 1024),
        "kib_max": sizes and round(max(sizes) / 1024),
        # 扩面池 = 一条档案字段都没有的 key，与 index.json 的 with_profile 同口径。
        "expand": total - with_profile,
        "refresh": with_profile,
        "profile_pct": _pct(with_profile, total),
        "fields": field_counts,
        # 文档里的日期按用户时区算（见 _today），与本地跑出来的口径保持一致。
        "today": _today(),
    }


def _sub(text: str, pattern: str, repl: str, missing: list[str], label: str) -> str:
    new_text, hits = re.subn(pattern, repl, text)
    if hits == 0:
        missing.append(label)
    return new_text


def sync_readme(text: str, v: dict[str, object]) -> tuple[str, list[str]]:
    missing: list[str] = []
    t = text

    # ---- §5.2 总体情况 ----
    t = _sub(
        t,
        r"(\| 记录数 \| )[\d,]+( \|)",
        rf"\g<1>{_fmt(v['total'])}\g<2>",
        missing,
        "README 5.2 记录数行",
    )
    t = _sub(
        t,
        r"\| 分片 \| \d+ 片 \|",
        f"| 分片 | {v['shard_count']} 片 |",
        missing,
        "README 5.2 分片行",
    )
    t = _sub(
        t,
        r"(\| `stats\.with_profile` \| )[\d,]+（[\d.]+%）( \|)",
        rf"\g<1>{_fmt(v['with_profile'])}（{v['profile_pct']}%）\g<2>",
        missing,
        "README 5.2 with_profile 行",
    )
    t = _sub(
        t,
        r"(\| `stats\.with_avatar` \| )[\d,]+( \|)",
        rf"\g<1>{_fmt(v['with_avatar'])}\g<2>",
        missing,
        "README 5.2 with_avatar 行",
    )
    t = _sub(
        t,
        r"(\| `stats\.with_alias` \| )[\d,]+( \|)",
        rf"\g<1>{_fmt(v['with_alias'])}\g<2>",
        missing,
        "README 5.2 with_alias 行",
    )
    t = _sub(
        t,
        r"(\| `stats\.with_conflict` \| )[\d,]+( \|)",
        rf"\g<1>{_fmt(v['with_conflict'])}\g<2>",
        missing,
        "README 5.2 with_conflict 行",
    )
    t = _sub(
        t,
        r"(\| `updated_at` \| `)[^`]*(` \|)",
        rf"\g<1>{v['updated_at']}\g<2>",
        missing,
        "README 5.2 updated_at 行",
    )
    t = _sub(
        t,
        r"(剩下的 )[\d,]+( 条只有身份与头像)",
        rf"\g<1>{_fmt(v['expand'])}\g<2>",
        missing,
        "README 5.2 扩面池句",
    )

    # ---- §5.2 逐字段表 ----
    fields: dict[str, int] = v["fields"]  # type: ignore[assignment]
    for name in FIELD_ROWS:
        t = _sub(
            t,
            r"(\| `" + re.escape(name) + r"` \|[^|]*\|[^|]*\| )[\d,]+( \| )[\d.]+%",
            rf"\g<1>{_fmt(fields[name])}\g<2>{_pct(fields[name], int(v['total']))}%",
            missing,
            f"README 5.2 字段 {name}",
        )

    # ---- §6.3 工作池 ----
    t = _sub(
        t,
        r"(\| 扩面池 `expand` \|[^\n]*\| )[\d,]+",
        rf"\g<1>{_fmt(v['expand'])}",
        missing,
        "README 6.3 扩面池",
    )
    t = _sub(
        t,
        r"(\| 复核池 `refresh` \|[^\n]*\| )[\d,]+",
        rf"\g<1>{_fmt(v['refresh'])}",
        missing,
        "README 6.3 复核池",
    )
    return t, missing


def sync_size_table(text: str, v: dict[str, object]) -> tuple[str, list[str]]:
    """README §5.4 数据规模表。"""
    missing: list[str] = []
    t = text
    t = _sub(
        t,
        r"\| 分片 \| 48 片，每片 [\d,]+–[\d,]+ 条 \|",
        f"| 分片 | 48 片，每片 {_fmt(v['count_min'])}–{_fmt(v['count_max'])} 条 |",
        missing,
        "README 5.4 分片行",
    )
    t = _sub(
        t,
        r"\| raw 总计 \| [\d,]+ B ≈ [\d.]+ MiB \|",
        f"| raw 总计 | {_fmt(v['raw_total'])} B ≈ {v['mib']} MiB |",
        missing,
        "README 5.4 raw 总计行",
    )
    t = _sub(
        t,
        r"\| 单片 raw \| [\d,]+ – [\d,]+ B（约 [\d,]+–[\d,]+ KiB） \|",
        f"| 单片 raw | {_fmt(v['size_min'])} – {_fmt(v['size_max'])} B"
        f"（约 {_fmt(v['kib_min'])}–{_fmt(v['kib_max'])} KiB） |",
        missing,
        "README 5.4 单片 raw 行",
    )
    t = _sub(
        t,
        r"\| 48 片 gzip 合计 \| [\d,]+ B ≈ [\d.]+ MiB \|",
        f"| 48 片 gzip 合计 | {_fmt(v['gzip_total'])} B ≈ {v['gzip_mib']} MiB |",
        missing,
        "README 5.4 gzip 行",
    )
    t = _sub(
        t,
        r"\| `index\.json` \| [\d,]+ B \|",
        f"| `index.json` | {_fmt(v['index_bytes'])} B |",
        missing,
        "README 5.4 index 行",
    )
    return t, missing


def sync_todo(text: str, v: dict[str, object]) -> tuple[str, list[str]]:
    missing: list[str] = []
    t = _sub(
        text,
        r"(`data/Actors/`：)[\d,]+ 条 / 48 片 / [\d,]+ B（约 [\d.]+ MiB），"
        r"`with_profile=[\d,]+`、`with_avatar=[\d,]+`、`with_alias=[\d,]+`（[\d-]+[^）]*）",
        rf"\g<1>{_fmt(v['total'])} 条 / 48 片 / {_fmt(v['raw_total'])} B（约 {v['mib']} MiB），"
        f"`with_profile={_fmt(v['with_profile'])}`、`with_avatar={_fmt(v['with_avatar'])}`、"
        f"`with_alias={_fmt(v['with_alias'])}`（{v['today']} 实测）",
        missing,
        "TODO 一期数据行",
    )
    return t, missing


def sync_data_readme(text: str, v: dict[str, object]) -> tuple[str, list[str]]:
    missing: list[str] = []
    t = _sub(
        text,
        r'"updated_at": "[^"]+",\n  "total": \d+,\n  "count": \d+,\n  "stats": \{[^}]*\},',
        f'"updated_at": "{v["updated_at"]}",\n'
        f'  "total": {v["total"]},\n'
        f'  "count": {v["total"]},\n'
        f'  "stats": {{"with_profile": {v["with_profile"]}, "with_avatar": {v["with_avatar"]}, '
        f'"with_alias": {v["with_alias"]}}},',
        missing,
        "data/Actors 清单示例",
    )
    t = _sub(
        t,
        r"（上面是 [\d-]+ 的实测值：[\d,]+ 条、单片 [\d,]+–[\d,]+ 条 / [\d,]+–[\d,]+ KiB、"
        r"全部 48 片合计 [\d,]+ B ≈ [\d.]+ MiB、gzip 约 [\d.]+ MiB；`index\.json` 本身 [\d,]+ B。",
        f"（上面是 {v['today']} 的实测值：{_fmt(v['total'])} 条、单片 "
        f"{_fmt(v['count_min'])}–{_fmt(v['count_max'])} 条 / "
        f"{_fmt(v['kib_min'])}–{_fmt(v['kib_max'])} KiB、全部 48 片合计 "
        f"{_fmt(v['raw_total'])} B ≈ {v['mib']} MiB、gzip 约 {v['gzip_mib']} MiB；"
        f"`index.json` 本身 {_fmt(v['index_bytes'])} B。",
        missing,
        "data/Actors 实测值说明",
    )
    return t, missing


def _handle_readme(text: str, values: dict[str, object]) -> tuple[str, list[str]]:
    text, gaps = sync_readme(text, values)
    text, more = sync_size_table(text, values)
    return text, gaps + more


HANDLERS = {
    "README.md": _handle_readme,
    "TODO.md": sync_todo,
    "data/Actors/README.md": sync_data_readme,
}


def sync(root: Path = ROOT) -> tuple[list[str], dict[str, list[str]]]:
    """返回（被改动的文件, 锚点缺失告警）。"""
    values = measure(root)

    changed: list[str] = []
    missing: dict[str, list[str]] = {}
    for name, handler in HANDLERS.items():
        path = root / name
        if not path.exists():
            continue
        before = path.read_text(encoding="utf-8")
        after, gaps = handler(before, values)
        if gaps:
            missing[name] = gaps
        if after != before:
            path.write_text(after, encoding="utf-8", newline="\n")
            changed.append(name)
    return changed, missing


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="同步文档里的数据规模数值")
    parser.add_argument("--check", action="store_true", help="只检查，不同步写盘")
    args = parser.parse_args(argv)

    if args.check:
        values = measure(ROOT)
        stale = []
        for name in DOC_TARGETS:
            path = ROOT / name
            if not path.exists():
                continue
            before = path.read_text(encoding="utf-8")
            after, _ = HANDLERS[name](before, values)
            if after != before:
                stale.append(name)
        if stale:
            print("文档数值已过期: " + "、".join(stale))
            return 1
        print("文档数值与当前数据一致")
        return 0

    changed, missing = sync()
    if changed:
        print("已同步: " + "、".join(changed))
    else:
        print("文档数值已是当前口径,无需改动")
    if missing:
        for name, labels in missing.items():
            print(f"警告: {name} 里没找到锚点 {labels}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
