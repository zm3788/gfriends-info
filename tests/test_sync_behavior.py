"""调度与适配器行为的回归测试: 站点故障必须能被区分出来,熔断别太急。"""

from __future__ import annotations

import asyncio
import json

from scraper import aggregate
from scraper.sources import wikipedia
from scraper.sources.base import SourceError


def _run(coro):
    return asyncio.run(coro)


def test_wikipedia_raises_when_all_hosts_unreachable(monkeypatch):
    async def boom(*_args, **_kwargs):
        raise SourceError("连接超时")

    monkeypatch.setattr(wikipedia, "get_text", boom)
    try:
        _run(wikipedia.profile("篠田ゆう", wikipedia.RateLimiter(per_second=0)))
    except SourceError as exc:
        assert "连接超时" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("两个站都连不上时应该抛 SourceError,而不是静默返回 None")


def test_wikipedia_returns_none_when_page_missing(monkeypatch):
    async def answered(*_args, **_kwargs):
        return json.dumps({"query": {"pages": {"-1": {"title": "篠田ゆう", "missing": ""}}}})

    monkeypatch.setattr(wikipedia, "get_text", answered)
    assert _run(wikipedia.profile("篠田ゆう", wikipedia.RateLimiter(per_second=0))) is None


def test_breaker_opens_only_after_threshold(tmp_path):
    state = aggregate.State(state_dir=tmp_path)
    state.site_failed("minnano", "403")
    assert state.sites["minnano"]["skip_until"] is None
    state.site_failed("minnano", "403")
    assert state.sites["minnano"]["skip_until"] is None
    state.site_failed("minnano", "403")
    assert state.sites["minnano"]["skip_until"] is not None
    assert state.site_ready("minnano") is False


def test_record_miss_does_not_penalize(tmp_path):
    state = aggregate.State(state_dir=tmp_path)
    state.record_miss("没资料的人")
    entry = state.actors["没资料的人"]
    assert entry["fail_streak"] == 0
    assert entry["next_due"] is not None
    assert state.due("没资料的人") is False


def test_state_save_leaves_heartbeat_alone(tmp_path):
    state = aggregate.State(state_dir=tmp_path)
    state.save()
    assert not (tmp_path / "heartbeat.json").exists()
    assert (tmp_path / "actors.json").exists()
    assert (tmp_path / "sites.json").exists()


def test_due_names_filters_before_limit(tmp_path):
    state = aggregate.State(state_dir=tmp_path)
    state.record_attempt("甲", ok=True, fields_hash=None)  # 排到 30 天后
    picked = aggregate.due_names(state, limit=2, names=["甲", "乙", "丙", "丁"])
    # 先截前 2 个再筛到期会得到空列表,那样名单后面的名字永远轮不到
    assert picked == ["乙", "丙"]


def test_due_names_puts_retried_people_behind_untried(tmp_path):
    """退避到期的人不能凭字典序插回队首,否则队尾从没试过的永远轮不上。"""
    state = aggregate.State(state_dir=tmp_path)
    # 甲: 昨天失败过一次(已退避到期);丙: 刚刚失败(也已到期,退避更近)
    state.actors["甲"] = {"last_attempt": "2027-01-01T00:00:00Z", "next_due": "2027-01-01T01:00:00Z"}
    state.actors["丙"] = {"last_attempt": "2027-01-02T06:00:00Z", "next_due": "2027-01-02T07:00:00Z"}
    # 乙: 从没试过

    picked = aggregate.due_names(state, names=["甲", "乙", "丙"])
    assert picked == ["乙", "甲", "丙"]
