"""上一轮摘要与告警口径的回归测试。"""

from __future__ import annotations

from tools.round_summary import render, warnings_of


def _payload(**l2):
    return {"at": "2027-01-02T00:00:00Z", "sites": ["wikipedia"], "l2": l2}


def test_budget_exhausted_is_warned():
    assert any("预算用尽" in line for line in warnings_of(_payload(names=8, skipped=3, budget_exhausted=True)))


def test_crashed_adapter_is_warned():
    assert any("适配器抛异常" in line for line in warnings_of(_payload(names=1, crashed=1)))


def test_quiet_round_is_not_a_warning():
    payload = _payload(names=5, skipped=5, shards_written=0, state_pruned=0)
    assert warnings_of(payload) == []
    assert "没有片变化" in render(payload)


def test_a_few_dropped_values_is_normal_but_a_flood_is_warned():
    few = _payload(names=5, dropped_values=3, dropped_samples=["height=300"])
    assert warnings_of(few) == []
    assert "脏值过滤: 3" in render(few)

    flood = _payload(
        names=5,
        dropped_values=41,
        dropped_samples=["birthday='1901-00-00'"],
    )
    assert any("脏值过滤 41" in line for line in warnings_of(flood))


def test_stale_site_pruning_is_reported_not_warned():
    """站点状态收敛是常规动作,只在摘要里提一句,不当异常。"""
    payload = _payload(names=5, stale_sites=4)
    assert warnings_of(payload) == []
    assert "清掉 4 个不在本轮的站点" in render(payload)
