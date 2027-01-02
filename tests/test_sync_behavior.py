"""调度与适配器行为的回归测试: 站点故障必须能被区分出来,熔断别太急。"""

from __future__ import annotations

import asyncio
import json
import time
from types import SimpleNamespace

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
    state.record_attempt("甲", ok=True)  # 排到 30 天后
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


def _bind_sync(monkeypatch, tmp_path):
    """把 sync_l2 的落盘与状态都指到临时目录,别碰真数据。"""
    real_state = aggregate.State
    monkeypatch.setattr(aggregate, "existing_records", lambda: {})
    monkeypatch.setattr(aggregate, "State", lambda **kwargs: real_state(state_dir=tmp_path))
    packed: list[list[dict]] = []
    monkeypatch.setattr(
        aggregate.actors_store,
        "pack",
        lambda records: packed.append(records) or {"total": len(records), "shards_written": 0},
    )
    return packed


def _slow_source(delay: float, hits: dict | None = None):
    async def profile(name, limiter=None, hints=()):
        await asyncio.sleep(delay)
        return (hits or {}).get(name)

    return SimpleNamespace(profile=profile)


def test_sync_l2_fetches_sites_concurrently(monkeypatch, tmp_path):
    """各站域名与限速器都独立,串行 await 等于把每人耗时原样叠加。"""
    _bind_sync(monkeypatch, tmp_path)
    monkeypatch.setattr(aggregate.sources, "slow", _slow_source(0.06), raising=False)
    monkeypatch.setattr(aggregate.sources, "slow2", _slow_source(0.06), raising=False)
    monkeypatch.setattr(aggregate.sources, "slow3", _slow_source(0.06), raising=False)

    started = time.monotonic()
    asyncio.run(aggregate.sync_l2(["某甲"], ["slow", "slow2", "slow3"], verbose=False))
    elapsed = time.monotonic() - started
    # 串行是 0.18 秒起; 并发应接近单个 0.06 秒
    assert elapsed < 0.14, f"三站没有并发: {elapsed:.3f}s"


def test_sync_l2_stops_at_budget_and_still_packs(monkeypatch, tmp_path):
    """被 CI 的 timeout 杀掉会整轮白跑; 预算到点必须收尾写盘。"""
    packed = _bind_sync(monkeypatch, tmp_path)
    monkeypatch.setattr(aggregate.sources, "slow", _slow_source(0.03), raising=False)
    # 塞一条孤儿状态: 收尾的 prune 必须顺手清掉,并记进 stats
    orphan = aggregate.State(state_dir=tmp_path)
    orphan.actors["哪都没有这个人"] = {"last_attempt": "2027-01-01T00:00:00Z"}
    orphan.save()
    names = [f"演员{i}" for i in range(8)]

    stats = asyncio.run(
        aggregate.sync_l2(names, ["slow"], verbose=False, budget_seconds=0.05)
    )
    assert stats["budget_exhausted"] is True
    assert stats["skipped"] < len(names)  # 没把 8 个都跑完
    assert packed, "收尾时仍然要写盘"
    assert stats["state_pruned"] >= 1, "预算用尽也要走收尾,顺手把孤儿清掉"
    assert "哪都没有这个人" not in aggregate.State(state_dir=tmp_path).actors


def _crashing_source():
    async def profile(name, limiter=None, hints=()):
        raise RuntimeError("适配器解析崩了")

    return SimpleNamespace(profile=profile)


def test_sync_l2_drops_site_state_outside_this_round(monkeypatch, tmp_path):
    """收尾收敛站点状态: 只留本轮跑过的站,本地跑过但不在本轮的条目要清掉。"""
    _bind_sync(monkeypatch, tmp_path)
    monkeypatch.setattr(aggregate.sources, "slow", _slow_source(0.0), raising=False)
    seeded = aggregate.State(state_dir=tmp_path)
    seeded.site_ok("minnano")  # 本机历史
    seeded.site_ok("javdb")
    seeded.save()

    stats = asyncio.run(aggregate.sync_l2(["某甲"], ["slow"], verbose=False))
    assert stats["stale_sites"] == 2
    assert set(aggregate.State(state_dir=tmp_path).sites) == {"slow"}


def test_one_site_crash_does_not_kill_the_round(monkeypatch, tmp_path):
    """整轮只有最后一次 pack(): 单站抛非 SourceError 异常时必须继续,不能把抓到的那份丢掉。"""
    packed = _bind_sync(monkeypatch, tmp_path)
    monkeypatch.setattr(aggregate.sources, "boom", _crashing_source(), raising=False)
    ok_result = {
        "某甲": SimpleNamespace(
            fields={"height": 167}, aliases=[], image_urls=[], provider_id="1", source_url="https://example.com/x"
        )
    }
    monkeypatch.setattr(aggregate.sources, "good", _slow_source(0.0, hits=ok_result), raising=False)

    stats = asyncio.run(aggregate.sync_l2(["某甲"], ["boom", "good"], verbose=False))
    assert stats["crashed"] == 1
    assert stats["sites_detail"]["boom"]["crashed"] == 1
    # 站点没被记成故障(崩的是解析代码,不是站点不可达),不触发熔断
    assert stats["site_failures"] == 1
    assert packed and packed[0][0]["height"] == 167, "另一站抓到的结果必须落盘"
