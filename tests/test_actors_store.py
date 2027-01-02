"""数据层与合并规则的单元测试: 分片可逆、桶稳定、校验能挡住坏数据。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scraper.models import make_record, merge
from tools import actors_store, validate


def _record(name: str, **kwargs) -> dict:
    return make_record(name, kwargs.pop("source", "gfriends"), **kwargs)


def test_bucket_is_stable_and_in_range() -> None:
    assert actors_store.fnv1a32("三上悠亜") == actors_store.fnv1a32("三上悠亜")
    for name in ("三上悠亜", "Asakura Maria", "葵", "a" * 40):
        assert 0 <= actors_store.bucket(name, 48) < 48
    # 分片数变化时归属随 shard_count 重新计算,不是写死的
    assert {actors_store.bucket("三上悠亜", count) for count in (48, 96)} <= set(range(96))


def test_pack_unpack_roundtrip(tmp_path: Path) -> None:
    items = [_record(f"测试演员{index:04d}") for index in range(120)]
    index = actors_store.pack(items, tmp_path)
    assert index["total"] == 120
    assert index["count"] == 120
    assert len(index["shards"]) == actors_store.DEFAULT_SHARD_COUNT
    assert sum(entry["count"] for entry in index["shards"]) == 120

    back = actors_store.unpack(tmp_path)
    assert {item["key"] for item in back} == {item["key"] for item in items}

    summary = actors_store.check(tmp_path)
    assert summary["total"] == 120


def test_pack_rejects_duplicate_key(tmp_path: Path) -> None:
    items = [_record("重复"), _record("重复")]
    with pytest.raises(actors_store.DataError):
        actors_store.pack(items, tmp_path)


def test_unpack_detects_tampering(tmp_path: Path) -> None:
    actors_store.pack([_record(f"演员{index:04d}") for index in range(10)], tmp_path)
    shard = tmp_path / "shard-00.json"
    shard.write_bytes(shard.read_bytes().replace(b'"items"', b'"items" ', 1))
    with pytest.raises(actors_store.DataError):
        actors_store.unpack(tmp_path)


def test_pack_removes_stale_shards(tmp_path: Path) -> None:
    actors_store.pack([_record(f"演员{index:04d}") for index in range(10)], tmp_path, shard_count=8)
    actors_store.pack([_record(f"演员{index:04d}") for index in range(10)], tmp_path, shard_count=4)
    assert len(list(tmp_path.glob("shard-*.json"))) == 4


def test_validate_accepts_good_record() -> None:
    record = _record("三上悠亜", fields={"birthday": "1993-08-16", "height": 159, "cup": "G"})
    errors: list[str] = []
    validate.validate_item(record, errors)
    assert errors == []


@pytest.mark.parametrize(
    "fields,expected",
    [
        ({"birthday": "1993-13-01"}, "birthday"),
        ({"height": 999}, "height"),
        ({"cup": "Z"}, "cup"),
    ],
)
def test_validate_rejects_bad_values(fields: dict, expected: str) -> None:
    # make_record 现在入库前就把脏值清掉了,这里直接往记录里塞,验证校验端仍能兜住手改/旧数据
    record = _record("演员")
    record.update(fields)
    errors: list[str] = []
    validate.validate_item(record, errors)
    assert any(expected in message for message in errors)


def test_validate_rejects_empty_string_field() -> None:
    record = _record("演员")
    record["overview"] = ""
    errors: list[str] = []
    validate.validate_item(record, errors)
    assert any("overview" in message for message in errors)


def test_merge_prefers_higher_priority_source() -> None:
    old = _record("演员", source="javdb", fields={"height": 160})
    new = _record("演员", source="minnano", fields={"height": 158})
    merged = merge(old, new)
    assert merged["height"] == 158
    assert merged["field_sources"]["height"] == "minnano"


def test_merge_keeps_higher_priority_when_lower_arrives_later() -> None:
    old = _record("演员", source="minnano", fields={"height": 158})
    new = _record("演员", source="javdb", fields={"height": 170})
    merged = merge(old, new)
    assert merged["height"] == 158


def test_merge_unions_aliases_and_images() -> None:
    old = _record("演员", aliases=["旧名"], image_urls=["https://a/1.jpg"])
    new = _record("演员", aliases=["别名二"], image_urls=["https://a/2.jpg"])
    merged = merge(old, new)
    assert merged["aliases"] == ["旧名", "别名二"]
    assert merged["image_urls"] == ["https://a/1.jpg", "https://a/2.jpg"]


def test_index_updated_at_is_utc_iso(tmp_path: Path) -> None:
    index = actors_store.pack([_record("演员")], tmp_path)
    assert index["updated_at"].endswith("Z")
    assert len(index["updated_at"]) == len("2027-01-01T00:00:00Z")


def test_index_json_is_last_write(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """写盘顺序: 片先落盘,index.json 最后写。"""
    order: list[str] = []
    original = actors_store._atomic_write

    def spy(path: Path, text: str, skip_if_same: bool = False) -> bool:
        order.append(Path(path).name)
        return original(path, text, skip_if_same=skip_if_same)

    monkeypatch.setattr(actors_store, "_atomic_write", spy)
    actors_store.pack([_record("演员")], tmp_path)
    assert order[-1] == "index.json"


def test_pack_skips_shards_whose_bytes_are_unchanged(tmp_path: Path) -> None:
    """每轮只动几个人却重写全部 48 片是纯白花的 IO;内容没变的片必须跳过。"""
    items = [_record(f"演员{index:04d}") for index in range(60)]
    first = actors_store.pack(items, tmp_path)
    assert first["shards_written"] == actors_store.DEFAULT_SHARD_COUNT

    marks = {path.name: path.stat().st_mtime_ns for path in tmp_path.glob("shard-*.json")}
    second = actors_store.pack(items, tmp_path)
    assert second["shards_written"] == 0
    assert {path.name: path.stat().st_mtime_ns for path in tmp_path.glob("shard-*.json")} == marks

    # 改一条记录: 只有它落到的那一片该被重写
    items[0] = _record(items[0]["key"], fields={"height": 158})
    third = actors_store.pack(items, tmp_path)
    assert third["shards_written"] == 1
    back = {item["key"]: item for item in actors_store.unpack(tmp_path)}
    assert back[items[0]["key"]]["height"] == 158


def test_pack_keeps_index_timestamp_when_nothing_changed(tmp_path):
    """空跑一轮不该刷新清单时间: 否则每轮都产生一次"只改时间戳"的提交。"""
    items = [{"key": "某甲", "name": "某甲", "height": 160, "updated_at": "2027-01-01T00:00:00Z"}]
    first = actors_store.pack(items, data_dir=tmp_path, shard_count=4)
    second = actors_store.pack(items, data_dir=tmp_path, shard_count=4)
    assert second["shards_written"] == 0
    assert second["updated_at"] == first["updated_at"]

    third = actors_store.pack(
        [dict(items[0], height=161)], data_dir=tmp_path, shard_count=4, updated_at="2027-02-02T00:00:00Z"
    )
    assert third["shards_written"] == 1
    assert third["updated_at"] == "2027-02-02T00:00:00Z", "内容变了,时间必须前进"


def test_pack_counts_records_with_conflicts(tmp_path):
    """清单里要能直接看出"多少条记录在跨源打架",不然得扫全量分片。"""
    items = [
        {"key": "甲", "name": "甲", "conflicts": {"height": [{"source": "wikipedia", "value": 160}]}},
        {"key": "乙", "name": "乙"},
    ]
    index = actors_store.pack(items, data_dir=tmp_path, shard_count=4)
    assert index["stats"]["with_conflict"] == 1
