"""合并契约的回归测试: 跨源冲突留痕、``updated_at`` 只在内容变化时前进。

对应 README §5.2 的两条约定与 `schema 2` 新增的可选字段 ``conflicts``。
"""

from __future__ import annotations

from scraper.models import CONFLICT_LIMIT, merge, make_record
from tools.validate import validate_item


def _rec(source: str, **fields):
    return make_record(fields.pop("name", "某甲"), source, fields=fields)


def test_lower_priority_loser_is_recorded_as_conflict():
    old = _rec("minnano", height=167)
    new = _rec("wikipedia", height=160)
    merged = merge(old, new)
    # 胜者(minnano)留在正式字段
    assert merged["height"] == 167
    assert merged["field_sources"]["height"] == "minnano"
    # 输家的值留痕
    assert merged["conflicts"] == {"height": [{"source": "wikipedia", "value": 160}]}


def test_higher_priority_winner_records_old_value_as_conflict():
    old = _rec("wikipedia", height=160)
    new = _rec("minnano", height=167)
    merged = merge(old, new)
    assert merged["height"] == 167
    assert merged["conflicts"]["height"] == [{"source": "wikipedia", "value": 160}]


def test_same_source_updating_itself_is_not_a_conflict():
    old = _rec("minnano", height=165)
    new = _rec("minnano", height=167)
    merged = merge(old, new)
    assert merged["height"] == 167
    assert "conflicts" not in merged


def test_conflict_entries_are_dropped_once_they_match_current_value():
    old = _rec("minnano", height=167)
    old["conflicts"] = {"height": [{"source": "wikipedia", "value": 160}, {"source": "javdb", "value": 167}]}
    merged = merge(old, _rec("wikidata", height=170))
    # javdb 那条与当前值相同,应被清掉;新的输家 wikidata 补进来
    assert merged["conflicts"]["height"] == [
        {"source": "wikipedia", "value": 160},
        {"source": "wikidata", "value": 170},
    ]


def test_conflict_list_is_capped():
    old = _rec("minnano", height=167)
    old["conflicts"] = {
        "height": [{"source": "wikipedia", "value": 160 + i} for i in range(CONFLICT_LIMIT)]
    }
    merged = merge(old, _rec("javdb", height=175))
    assert len(merged["conflicts"]["height"]) == CONFLICT_LIMIT


def test_updated_at_stays_when_nothing_new_arrives():
    old = _rec("minnano", height=167)
    merged = merge(old, _rec("wikipedia", height=167))
    assert merged["updated_at"] == old["updated_at"]


def test_updated_at_advances_when_a_field_changes():
    old = _rec("minnano", height=165)
    new = _rec("minnano", height=167)
    merged = merge(old, new)
    assert merged["updated_at"] == new["updated_at"]


def test_valid_conflict_structure_passes_validation():
    item = _rec("minnano", height=167)
    item["conflicts"] = {"height": [{"source": "wikipedia", "value": 160}]}
    errors: list[str] = []
    validate_item(item, errors)
    assert errors == []


def test_stale_or_malformed_conflicts_are_rejected():
    item = _rec("minnano", height=167)
    item["conflicts"] = {"height": [{"source": "wikipedia", "value": 167}]}
    errors: list[str] = []
    validate_item(item, errors)
    assert any("陈旧冲突" in message for message in errors)

    bad = _rec("minnano", height=167)
    bad["conflicts"] = {"not_a_field": [{"source": "wikipedia", "value": 1}]}
    errors = []
    validate_item(bad, errors)
    assert any("不在可冲突字段集里" in message for message in errors)
