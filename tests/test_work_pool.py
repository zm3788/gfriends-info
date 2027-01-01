"""工作池派生的回归测试。

背景: ``priority.txt`` 只是建库初期的一次性种子(把基础库快速铺开)。种子抓完之后
``due_names`` 仍然只读这份名单,于是 ``due=0``、循环空转,而数据里上万条无档案的
key 从来没排上队。这里锁住"工作池来自已发布数据"的行为。
"""

from __future__ import annotations

from scraper import aggregate


def _rec(name: str, **fields) -> dict:
    item = {"key": name, "name": name}
    item.update(fields)
    return item


def test_work_pool_comes_from_data_not_seed(monkeypatch):
    records = {
        "无档案C": _rec("无档案C"),
        "无档案A": _rec("无档案A", image_urls=["x"]),  # 只有头像不算有档案
        "有档案B": _rec("有档案B", birthday="1998-03-18"),
        "有档案D": _rec("有档案D", cup="I"),
    }
    monkeypatch.setattr(aggregate, "existing_records", lambda: records)
    monkeypatch.setattr(aggregate, "load_names", lambda limit=None: ["种子甲", "种子乙"])

    expand, refresh = aggregate.derived_pools()
    assert expand == ["无档案A", "无档案C"]
    assert refresh == ["有档案B", "有档案D"]

    pool = aggregate.work_pool()
    assert pool == ["无档案A", "无档案C", "有档案B", "有档案D"]
    assert "种子甲" not in pool


def test_work_pool_falls_back_to_seed_when_no_data(monkeypatch):
    monkeypatch.setattr(aggregate, "existing_records", lambda: {})
    monkeypatch.setattr(aggregate, "load_names", lambda limit=None: ["种子甲"])
    assert aggregate.work_pool() == ["种子甲"]


def test_seed_pool_still_selectable(monkeypatch):
    monkeypatch.setattr(aggregate, "existing_records", lambda: {"某甲": _rec("某甲")})
    monkeypatch.setattr(aggregate, "load_names", lambda limit=None: ["种子甲"])
    assert aggregate.work_pool(aggregate.POOL_SEED) == ["种子甲"]
    assert aggregate.work_pool(aggregate.POOL_DATA) == ["某甲"]


def test_derived_pool_respects_next_due(tmp_path, monkeypatch):
    state = aggregate.State(state_dir=tmp_path)
    state.record_attempt("已抓过", ok=True, fields_hash=None)  # 30 天后才到期
    monkeypatch.setattr(
        aggregate,
        "existing_records",
        lambda: {"已抓过": _rec("已抓过"), "没抓过": _rec("没抓过")},
    )
    assert aggregate.due_names(state, pool_source=aggregate.POOL_DATA) == ["没抓过"]


def test_has_profile_matches_stats_field_list():
    assert aggregate.has_profile(_rec("甲", height=158)) is True
    assert aggregate.has_profile(_rec("甲", overview="简介")) is True
    assert aggregate.has_profile(_rec("甲", height=0)) is False
    assert aggregate.has_profile(_rec("甲", aliases=["别名"])) is False
