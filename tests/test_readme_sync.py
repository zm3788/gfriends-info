"""`tools/sync_readme_stats.py` 的锚点替换与幂等性测试。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from tools import sync_readme_stats as sync


def _field_rows() -> list[str]:
    """README §5.2 字段表的假行: 数字全写错, 用来验证脚本会把它们改对。"""
    return [
        "| `key` | string | 稳定键 | 9,999 | 99.9% |",
        "| `name` | string | 展示名 | 9,999 | 99.9% |",
        "| `aliases` | string[] | 别名 | 9,999 | 99.9% |",
        "| `gender` | string | `female` / `male` / `unknown` | 9,999 | 99.9% |",
        "| `birthday` | string | `YYYY-MM-DD` | 9,999 | 99.9% |",
        "| `birthplace` | string | 出生地 | 9,999 | 99.9% |",
        "| `height` | number | cm | 9,999 | 99.9% |",
        "| `bust` | number | cm | 9,999 | 99.9% |",
        "| `waist` | number | cm | 9,999 | 99.9% |",
        "| `hip` | number | cm | 9,999 | 99.9% |",
        "| `cup` | string | A–K | 9,999 | 99.9% |",
        "| `overview` | string | 简介 | 9,999 | 99.9% |",
        "| `tagline` | string | 短句 | 9,999 | 99.9% |",
        "| `image_urls` | string[] | 头像 URL | 9,999 | 99.9% |",
        "| `provider_ids` | object | 站点 → ID | 9,999 | 99.9% |",
        "| `source_urls` | object | 站点 → 页面 | 9,999 | 99.9% |",
        "| `field_sources` | object | 字段 → 来源 | 9,999 | 99.9% |",
        "| `updated_at` | string | UTC ISO | 9,999 | 99.9% |",
    ]


def _build_tree(tmp_path: Path) -> Path:
    data = tmp_path / "data" / "Actors"
    data.mkdir(parents=True)

    shards = {
        "shard-00.json": {"items": [{"key": "あさひ", "name": "あさひ", "birthday": "1990-01-01"}]},
        "shard-01.json": {"items": [{"key": "いちか", "name": "いちか"}]},
    }
    entries = []
    for name, payload in shards.items():
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        (data / name).write_bytes(raw)
        entries.append(
            {
                "name": name,
                "count": len(payload["items"]),
                "bytes": len(raw),
                "sha256": hashlib.sha256(raw).hexdigest(),
            }
        )

    index = {
        "schema": 1,
        "algorithm": "fnv1a32-mod",
        "shard_count": 2,
        "updated_at": "2027-01-01T00:00:00Z",
        "total": 2,
        "count": 2,
        "stats": {"with_profile": 1, "with_avatar": 2, "with_alias": 0},
        "shards": entries,
    }
    (data / "index.json").write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")

    readme = "\n".join(
        [
            "- 状态：一期已上线，当前数据规模与逐字段填充率统一看 §5.2。",
            "| 记录数 | 9,999 |",
            "| 分片 | 9 片 |",
            "| `stats.with_profile` | 9,999（99.9%） |",
            "| `stats.with_avatar` | 9,999 |",
            "| `stats.with_alias` | 9,999 |",
            "| `stats.with_conflict` | 9,999 |",
            "| `updated_at` | `2020-01-01T00:00:00Z` |",
            "剩下的 9,999 条只有身份与头像，就是扩面池（§6.3）。",
            *_field_rows(),
            "| 扩面池 `expand` | 口径 | 用途 | 9,999（说明） |",
            "| 复核池 `refresh` | 口径 | 用途 | 9 |",
            "| 分片 | 48 片，每片 9–9 条 |",
            "| raw 总计 | 9 B ≈ 0.0 MiB |",
            "| 单片 raw | 9 – 9 B（约 9–9 KiB） |",
            "| 48 片 gzip 合计 | 9 B ≈ 0.0 MiB |",
            "| `index.json` | 9 B |",
        ]
    )
    (tmp_path / "README.md").write_text(readme + "\n", encoding="utf-8", newline="\n")

    todo = "- 已发布 `data/Actors/`：9,999 条 / 48 片 / 9 B（约 0.0 MiB），`with_profile=9`、`with_avatar=9`、`with_alias=9`（2020-01-01 实测）。"
    (tmp_path / "TODO.md").write_text(todo + "\n", encoding="utf-8", newline="\n")

    data_readme = "\n".join(
        [
            "```json",
            "{",
            '  "schema": 1,',
            '  "updated_at": "2020-01-01T00:00:00Z",',
            '  "total": 9,',
            '  "count": 9,',
            '  "stats": {"with_profile": 9, "with_avatar": 9, "with_alias": 9},',
            "}",
            "```",
            "（上面是 2020-01-01 的实测值：9 条、单片 9–9 条 / 9–9 KiB、全部 48 片合计 9 B ≈ 0.0 MiB、gzip 约 0.0 MiB；`index.json` 本身 9 B。数值会随每轮同步变化。）",
        ]
    )
    (data / "README.md").write_text(data_readme + "\n", encoding="utf-8", newline="\n")
    return tmp_path


def test_sync_updates_all_numbers(tmp_path: Path) -> None:
    root = _build_tree(tmp_path)
    changed, missing = sync.sync(root)

    assert missing == {}
    assert sorted(changed) == ["README.md", "TODO.md", "data/Actors/README.md"]

    readme = (root / "README.md").read_text(encoding="utf-8")
    assert "| 记录数 | 2 |" in readme
    assert "| 分片 | 2 片 |" in readme
    assert "| `stats.with_profile` | 1（50.0%） |" in readme
    assert "| `stats.with_alias` | 0 |" in readme
    assert "| `stats.with_conflict` | 0 |" in readme
    assert "| `updated_at` | `2027-01-01T00:00:00Z` |" in readme
    assert "剩下的 1 条只有身份与头像" in readme
    assert "| 扩面池 `expand` | 口径 | 用途 | 1（说明） |" in readme
    assert "| 复核池 `refresh` | 口径 | 用途 | 1 |" in readme
    # 逐字段表: 条数与填充率都按现算重写
    assert "| `key` | string | 稳定键 | 2 | 100.0% |" in readme
    assert "| `birthday` | string | `YYYY-MM-DD` | 1 | 50.0% |" in readme
    assert "| `gender` | string | `female` / `male` / `unknown` | 0 | 0.0% |" in readme
    assert "| `image_urls` | string[] | 头像 URL | 0 | 0.0% |" in readme

    todo = (root / "TODO.md").read_text(encoding="utf-8")
    assert "`data/Actors/`：2 条 / 48 片" in todo

    data_readme = (root / "data" / "Actors" / "README.md").read_text(encoding="utf-8")
    assert '"total": 2,' in data_readme
    assert '"with_profile": 1' in data_readme
    assert "（上面是 " in data_readme and "2 条" in data_readme


def test_sync_is_idempotent(tmp_path: Path) -> None:
    root = _build_tree(tmp_path)
    sync.sync(root)
    changed, missing = sync.sync(root)

    assert changed == []
    assert missing == {}


def test_missing_anchor_is_reported(tmp_path: Path) -> None:
    root = _build_tree(tmp_path)
    (root / "TODO.md").write_text("- 换了个写法的发布说明\n", encoding="utf-8", newline="\n")

    _, missing = sync.sync(root)

    assert "TODO.md" in missing
    assert missing["TODO.md"] == ["TODO 一期数据行"]


def test_missing_field_row_is_reported(tmp_path: Path) -> None:
    root = _build_tree(tmp_path)
    readme = (root / "README.md").read_text(encoding="utf-8").replace(
        "| `cup` | string | A–K | 9,999 | 99.9% |", "| 罩杯 | 删了 |"
    )
    (root / "README.md").write_text(readme, encoding="utf-8", newline="\n")

    _, missing = sync.sync(root)

    assert missing["README.md"] == ["README 5.2 字段 cup"]
