"""演员数据的分片存储: bucket / pack / unpack / check.

规范见 ``data/Actors/README.md``。要点:

- ``bucket = FNV-1a32(key) % shard_count``,默认 48 片;片数可变,客户端只读 ``index.json``。
- 每片只有 ``{"items": [...]}``,``items`` 按 ``key`` 排序,减少 Git diff。
- 写盘顺序: 分片 → 最后 ``index.json``;``index.json`` 是整轮数据更新的提交点。
- 每片记录 ``bytes`` 与 ``sha256``,``index.json`` 汇总 ``total`` / ``count`` 与 ``stats``。
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any

SCHEMA = 2  # 2: 记录新增可选 conflicts 字段(跨源冲突留痕)
ALGORITHM = "fnv1a32-mod"
DEFAULT_SHARD_COUNT = 48
ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data" / "Actors"
STATE_DIR = ROOT / "state"

#: 参与 ``stats`` 的字段: 有没有档案 / 头像 / 别名
PROFILE_FIELDS = ("birthday", "birthplace", "height", "bust", "waist", "hip", "cup", "overview")


class DataError(RuntimeError):
    """数据不一致: 分片缺失、校验不过、index 与片对不上。"""


def fnv1a32(text: str) -> int:
    """FNV-1a 32 位哈希;偏移基数 2166136261,质数 16777619,每步 mod 2^32。"""
    value = 2166136261
    for byte in text.encode("utf-8"):
        value ^= byte
        value = (value * 16777619) & 0xFFFFFFFF
    return value


def bucket(key: str, shard_count: int) -> int:
    if shard_count <= 0:
        raise DataError(f"shard_count 非法: {shard_count}")
    return fnv1a32(key) % shard_count


def shard_name(index: int) -> str:
    return f"shard-{index:02d}.json"


def index_path(data_dir: Path) -> Path:
    return data_dir / "index.json"


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _atomic_write(path: Path, text: str, skip_if_same: bool = False) -> bool:
    """先写同目录临时文件再原子改名,避免中途被杀留下半截文件;返回是否真的写了。

    ``skip_if_same``: 内容与已有文件逐字节相同时直接跳过。每轮抓几十个人却重写全部
    48 片(22.7 MiB)纯属白花 IO,而内容没变的片本来也不会进 git diff。
    """
    payload = text.encode("utf-8")
    if skip_if_same and path.exists():
        try:
            if path.read_bytes() == payload:
                return False
        except OSError:
            pass
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return True


def _stats_of(items: list[dict[str, Any]]) -> dict[str, int]:
    with_profile = with_avatar = with_alias = with_conflict = 0
    for item in items:
        if any(item.get(field) not in (None, "", 0) for field in PROFILE_FIELDS):
            with_profile += 1
        if item.get("image_urls"):
            with_avatar += 1
        if item.get("aliases"):
            with_alias += 1
        if item.get("conflicts"):
            with_conflict += 1
    return {
        "with_profile": with_profile,
        "with_avatar": with_avatar,
        "with_alias": with_alias,
        # 跨源数值打架的记录数: 不看这个就得扫全量分片才知道有多少条在冲突
        "with_conflict": with_conflict,
    }


def pack(
    items: list[dict[str, Any]],
    data_dir: Path = DATA_DIR,
    shard_count: int = DEFAULT_SHARD_COUNT,
    updated_at: str | None = None,
) -> dict[str, Any]:
    """按 key 分桶写出全部片 + index.json;返回写出的 index 内容。

    同一个 key 出现多次视为调用方错误(聚合阶段就该合并完),直接报错。
    """
    seen: set[str] = set()
    for item in items:
        key = item.get("key")
        if not isinstance(key, str) or not key:
            raise DataError(f"记录缺 key: {item!r}")
        if key in seen:
            raise DataError(f"key 重复: {key}")
        seen.add(key)

    shards: list[list[dict[str, Any]]] = [[] for _ in range(shard_count)]
    for item in items:
        shards[bucket(item["key"], shard_count)].append(item)
    for group in shards:
        group.sort(key=lambda item: item["key"])

    written: list[dict[str, Any]] = []
    changed = 0
    for order, group in enumerate(shards):
        name = shard_name(order)
        text = _dumps({"items": group})
        raw = text.encode("utf-8")
        if _atomic_write(data_dir / name, text, skip_if_same=True):
            changed += 1
        written.append(
            {
                "name": name,
                "count": len(group),
                "bytes": len(raw),
                "sha256": hashlib.sha256(raw).hexdigest(),
            }
        )

    from datetime import UTC, datetime

    stats = _stats_of(items)
    # 什么都没变的轮次不要把清单刷成新时间: 否则每跑一轮就产生一次"只改了时间戳"的提交,
    # 而且 index 的 updated_at 也就失去"这份数据上次真的变了是什么时候"这个含义。
    previous: dict[str, Any] = {}
    if (path := index_path(data_dir)).exists():
        try:
            previous = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            previous = {}
    quiet = (
        changed == 0
        and previous.get("total") == len(items)
        and previous.get("count") == len(items)
        and previous.get("stats") == stats
        and previous.get("shard_count") == shard_count
        and previous.get("schema") == SCHEMA
    )

    index = {
        "schema": SCHEMA,
        "algorithm": ALGORITHM,
        "shard_count": shard_count,
        "updated_at": updated_at
        or (previous.get("updated_at") if quiet else None)
        or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total": len(items),
        "count": sum(entry["count"] for entry in written),
        "stats": stats,
        #: 本轮真正落盘的片数: 内容没变的片会跳过, 便于看"这轮到底动了多少"
        "shards_written": changed,
        "shards": written,
    }
    _atomic_write(index_path(data_dir), _dumps(index) + "\n")

    # 片数变少时清掉多余的旧片,避免客户端按 index.shards 之外的残留文件误判
    keep = {entry["name"] for entry in written}
    for path in data_dir.glob("shard-*.json"):
        if path.name not in keep:
            path.unlink()
    return index


def load_index(data_dir: Path = DATA_DIR) -> dict[str, Any]:
    path = index_path(data_dir)
    if not path.exists():
        raise DataError(f"缺清单: {path}")
    try:
        index = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise DataError(f"清单不是合法 JSON: {exc}") from exc
    if index.get("schema") != SCHEMA:
        raise DataError(f"schema 不兼容: {index.get('schema')}")
    if index.get("algorithm") != ALGORITHM:
        raise DataError(f"algorithm 不兼容: {index.get('algorithm')}")
    shards = index.get("shards")
    if not isinstance(shards, list) or len(shards) != index.get("shard_count"):
        raise DataError("index.shards 与 shard_count 不一致")
    return index


def unpack(data_dir: Path = DATA_DIR) -> list[dict[str, Any]]:
    """读回全量: 逐片校验 bytes / count,汇总后校验 total 与 key 唯一。"""
    index = load_index(data_dir)
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in index["shards"]:
        path = data_dir / entry["name"]
        if not path.exists():
            raise DataError(f"缺分片 {entry['name']}")
        raw = path.read_bytes()
        if len(raw) != entry["bytes"]:
            raise DataError(f"{entry['name']} bytes 不符: {len(raw)} != {entry['bytes']}")
        if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
            raise DataError(f"{entry['name']} sha256 不符")
        try:
            payload = json.loads(raw.decode("utf-8"))
        except ValueError as exc:
            raise DataError(f"{entry['name']} 不是合法 JSON: {exc}") from exc
        group = payload.get("items") if isinstance(payload, dict) else None
        if not isinstance(group, list):
            raise DataError(f"{entry['name']} 缺 items")
        if len(group) != entry["count"]:
            raise DataError(f"{entry['name']} count 不符: {len(group)} != {entry['count']}")
        for item in group:
            key = item.get("key")
            if not isinstance(key, str) or not key:
                raise DataError(f"{entry['name']} 有空 key")
            if key in seen:
                raise DataError(f"key 跨片重复: {key}")
            seen.add(key)
            if bucket(key, index["shard_count"]) != int(entry["name"][6:8]):
                raise DataError(f"{key} 不在归属分片 {entry['name']}")
        items.extend(group)
    if len(items) != index.get("total") or len(items) != index.get("count"):
        raise DataError(f"total/count 与实际条数不符: {len(items)} vs {index.get('total')}/{index.get('count')}")
    return items


def check(data_dir: Path = DATA_DIR) -> dict[str, Any]:
    """给 CLI 与 CI 用的体检: 返回摘要,不合格抛 DataError。"""
    index = load_index(data_dir)
    items = unpack(data_dir)
    total_bytes = sum(entry["bytes"] for entry in index["shards"])
    return {
        "schema": index["schema"],
        "shard_count": index["shard_count"],
        "total": len(items),
        "shards": len(index["shards"]),
        "bytes": total_bytes,
        "stats": index.get("stats", {}),
        "updated_at": index.get("updated_at"),
    }
