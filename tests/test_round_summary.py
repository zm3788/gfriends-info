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
