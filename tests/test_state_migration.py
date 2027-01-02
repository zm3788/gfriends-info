"""state 键迁移与瘦身的回归测试。

背景：状态原先按展示名做键、还写了两份没人读的字段（``fields_hash`` / ``last_ok``），
文件涨到 3.15 MB。迁移后按数据 ``key`` 归键、只留被读的三个字段（体积 2.18 MB）。
"""

from __future__ import annotations

from tools.migrate_state_keys import migrate


def test_migrate_renames_and_merges_by_key():
    actors = {
        "某甲": {"last_attempt": "2027-01-01T00:00:00Z", "next_due": "2027-02-01T00:00:00Z"},
        "某甲-1": {"last_attempt": "2027-01-02T00:00:00Z", "fail_streak": 2},
    }
    migrated, stats = migrate(actors, valid_keys={"某甲"})
    # 两个展示名落到同一个 key, 合并成一条
    assert list(migrated) == ["某甲"]
    assert stats["merged"] == 1
    # 留最近试过的那条的时间, 字段并集不丢
    assert migrated["某甲"]["last_attempt"] == "2027-01-02T00:00:00Z"
    assert migrated["某甲"]["fail_streak"] == 2
    assert migrated["某甲"]["next_due"] == "2027-02-01T00:00:00Z"


def test_migrate_drops_keys_outside_data_and_seeds():
    actors = {
        "在数据里": {"last_attempt": "2027-01-01T00:00:00Z"},
        "哪都没有": {"last_attempt": "2027-01-01T00:00:00Z"},
    }
    migrated, stats = migrate(actors, valid_keys={"在数据里"})
    assert list(migrated) == ["在数据里"]
    assert stats["dropped"] == 1


def test_migrate_strips_dead_fields():
    actors = {
        "某乙": {
            "last_attempt": "2027-01-01T00:00:00Z",
            "fail_streak": 0,
            "next_due": "2027-01-31T00:00:00Z",
            "fields_hash": "deadbeef",
            "last_ok": "2027-01-01T00:00:00Z",
        }
    }
    migrated, _ = migrate(actors, valid_keys={"某乙"})
    assert set(migrated["某乙"]) == {"last_attempt", "fail_streak", "next_due"}


def test_prune_drops_keys_outside_valid_set(tmp_path):
    """prune 只管"不在有效集合里就删"; 有效集合由调用方给(数据 key ∪ 种子 key)。"""
    from scraper import aggregate

    state = aggregate.State(state_dir=tmp_path)
    state.actors["在数据里"] = {"last_attempt": "2027-01-01T00:00:00Z"}
    state.actors["种子里的"] = {"last_attempt": "2027-01-01T00:00:00Z"}
    state.actors["哪都没有"] = {"last_attempt": "2027-01-01T00:00:00Z"}

    assert state.prune({"在数据里", "种子里的"}) == 1
    assert set(state.actors) == {"在数据里", "种子里的"}
