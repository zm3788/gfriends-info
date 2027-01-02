"""别名当检索词的回归测试。

背景: 抓取原先只拿 ``name`` 去各站搜,别名只用来"合并去重"和"回填内容"。可一个人
在源站可能只以另一种写法出现(中文译名 / 假名 / 罗马字),只查主名等于直接放弃。

这里锁三件事:
1. 挑哪些别名当检索词(字体优先级、过滤多人合串与无意义串);
2. 主名查不到时才启用、有档案的人不追问别名;
3. 适配器能拿别名去认结果行(不额外发请求)。
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from scraper import aggregate
from scraper.sources import minnano
from scraper.sources.base import SourceResult


def _item(name: str, **fields) -> dict:
    record = {"key": name, "name": name}
    record.update(fields)
    return record


def test_alias_queries_prefers_kana_then_latin():
    item = _item("小林真梨香", aliases=["小林真理香", "Marika Kobayashi", "まりか"])
    # 假名(日文站能查) > 罗马字(英文/日文 wiki 能查) > 汉字
    assert aggregate.alias_queries("小林真梨香", item) == ["まりか", "Marika Kobayashi"]


def test_alias_queries_drops_unusable_and_caps():
    item = _item("某甲", aliases=["某甲", "A(B、C)", "2001年出生", "あ", "あい", "あう", "あえ"])
    picked = aggregate.alias_queries("某甲", item, limit=2)
    assert picked == ["あい", "あう"]
    assert aggregate.alias_queries("某甲", item, limit=0) == []


def test_query_chain_starts_with_name():
    item = _item("某乙", aliases=["あるび"])
    assert aggregate.query_chain("某乙", item) == ["某乙", "あるび"]
    assert aggregate.query_chain("某乙", _item("某乙")) == ["某乙"]


def test_has_kana_any_sees_aliases():
    assert aggregate.has_kana_any("中文名", _item("中文名", aliases=["かな名"])) is True
    assert aggregate.has_kana_any("中文名", _item("中文名", aliases=["另一个中文"])) is False


def _fake_source(answer):
    """answer(name) -> SourceResult | None;把调用过的检索词记下来。"""

    async def profile(name, limiter=None, hints=()):
        answer.calls.append((name, tuple(hints)))
        return answer.records.get(name)

    return SimpleNamespace(profile=profile)


def _run_sync(names, sites, alias_limit, monkeypatch, tmp_path, current, answer):
    real_state = aggregate.State
    monkeypatch.setattr(aggregate, "existing_records", lambda: dict(current))
    monkeypatch.setattr(aggregate, "State", lambda: real_state(state_dir=tmp_path))
    packed: list[list[dict]] = []
    monkeypatch.setattr(aggregate.actors_store, "pack", lambda records: packed.append(records) or {"total": len(records)})
    for site, module in sites.items():
        monkeypatch.setattr(aggregate.sources, site, module, raising=False)
    stats = asyncio.run(
        aggregate.sync_l2(names, list(sites), verbose=False, alias_limit=alias_limit)
    )
    return stats, packed


def test_sync_l2_falls_back_to_alias_when_main_name_misses(monkeypatch, tmp_path):
    current = {"某丙": _item("某丙", aliases=["あるひ"], image_urls=["x.jpg"])}
    answer = SimpleNamespace(calls=[], records={"あるひ": SourceResult(fields={"height": 158})})

    stats, packed = _run_sync(
        ["某丙"], {"fake": _fake_source(answer)}, 2, monkeypatch, tmp_path, current, answer
    )

    assert answer.calls[0] == ("某丙", ("あるひ",))  # 别名同时作为匹配线索传下去
    assert [call[0] for call in answer.calls] == ["某丙", "あるひ"]
    assert stats["alias_attempts"] == 1
    assert stats["alias_hits"] == 1
    assert stats["updated"] == 1
    final = {item["key"]: item for item in packed[-1]}
    assert list(final) == ["某丙"]  # 还是同一条记录,没按别名另起一条
    assert final["某丙"]["height"] == 158
    assert "あるひ" in final["某丙"]["aliases"]


def test_sync_l2_retries_alias_for_partial_profile(monkeypatch, tmp_path):
    # 有生日但三围全空(复核池里的典型状态) —— 别名同样是旧芸名,值得再查一遍
    current = {"某己": _item("某己", aliases=["あるか"], birthday="1994-02-02")}
    answer = SimpleNamespace(calls=[], records={"あるか": SourceResult(fields={"bust": 88})})

    stats, packed = _run_sync(
        ["某己"], {"fake": _fake_source(answer)}, 2, monkeypatch, tmp_path, current, answer
    )

    assert [call[0] for call in answer.calls] == ["某己", "あるか"]
    assert stats["alias_hits"] == 1
    final = {item["key"]: item for item in packed[-1]}
    assert final["某己"]["bust"] == 88


def test_sync_l2_does_not_retry_alias_when_profile_is_complete(monkeypatch, tmp_path):
    current = {
        "某丁": _item(
            "某丁",
            aliases=["あるへ"],
            birthday="1990-01-01",
            height=160,
            bust=85,
            waist=58,
            hip=86,
        )
    }
    answer = SimpleNamespace(calls=[], records={"あるへ": SourceResult(fields={"height": 158})})

    stats, _ = _run_sync(
        ["某丁"], {"fake": _fake_source(answer)}, 2, monkeypatch, tmp_path, current, answer
    )

    assert [call[0] for call in answer.calls] == ["某丁"]
    assert stats["alias_attempts"] == 0
    assert stats["alias_hits"] == 0
    assert stats["miss"] == 1


def test_sync_l2_alias_limit_zero_disables_fallback(monkeypatch, tmp_path):
    current = {"某戊": _item("某戊", aliases=["あるほ"])}
    answer = SimpleNamespace(calls=[], records={"あるほ": SourceResult(fields={"height": 155})})

    stats, _ = _run_sync(
        ["某戊"], {"fake": _fake_source(answer)}, 0, monkeypatch, tmp_path, current, answer
    )

    assert [call[0] for call in answer.calls] == ["某戊"]
    assert stats["alias_attempts"] == 0


def test_minnano_pick_accepts_alias_label():
    html = (
        '<a href="actress1.html">まるか</a>'
        '<a href="actress2.html">别人</a>'
    )
    # 主名对不上,别名对得上 —— 就是这个人的页面
    assert minnano._pick(html, "真梨香", ["まるか"]) == "actress1.html"
    # 两个名字都不对,就不硬匹配
    assert minnano._pick(html, "真梨香") is None
