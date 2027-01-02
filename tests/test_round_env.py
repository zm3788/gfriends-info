"""每条入口该跑什么参数: 五种触发方式逐个钉住。

`schedule` 事件没法手动触发,写错了要等第二天那一轮才知道 —— 所以这条映射必须有单测。
"""

from __future__ import annotations

import pytest

from tools.round_env import MAIN_CRON, ROMAN_CRON, resolve


def _base(**kwargs: str) -> dict[str, str]:
    env = {"EVENT_NAME": "", "EVENT_SCHEDULE": ""}
    env.update(kwargs)
    return env


def test_main_cron_round():
    got = resolve(_base(EVENT_NAME="schedule", EVENT_SCHEDULE=MAIN_CRON))
    assert (got["LIMIT"], got["SITES"], got["SCRIPT"], got["SKIP_L1"]) == (
        "400",
        "wikipedia,wikidata",
        "",
        "false",
    )


def test_roman_cron_round():
    got = resolve(_base(EVENT_NAME="schedule", EVENT_SCHEDULE=ROMAN_CRON))
    assert (got["LIMIT"], got["SITES"], got["SCRIPT"], got["SKIP_L1"]) == (
        "200",
        "javdatabase",
        "roman",
        "true",
    )
    assert "罗马字" in got["ROUND_LABEL"]


def test_push_round_is_small():
    got = resolve(_base(EVENT_NAME="push"))
    assert got["LIMIT"] == "30"
    assert got["SITES"] == "wikipedia,wikidata"


def test_manual_inputs_win():
    got = resolve(
        _base(
            EVENT_NAME="workflow_dispatch",
            IN_LIMIT="200",
            IN_SITES="javdatabase",
            IN_SCRIPT="roman",
            IN_SKIP_L1="true",
        )
    )
    assert (got["LIMIT"], got["SITES"], got["SCRIPT"], got["SKIP_L1"]) == (
        "200",
        "javdatabase",
        "roman",
        "true",
    )


def test_manual_defaults_follow_main_round():
    got = resolve(_base(EVENT_NAME="workflow_dispatch"))
    assert (got["LIMIT"], got["SITES"], got["SCRIPT"]) == ("400", "wikipedia,wikidata", "")


def test_unknown_cron_is_visible_in_label():
    """新加 cron 却忘了登记: 按主轮跑,但标签要能把这件事喊出来。"""
    got = resolve(_base(EVENT_NAME="schedule", EVENT_SCHEDULE="0 0 1 1 *"))
    assert got["SITES"] == "wikipedia,wikidata"
    assert "未知" in got["ROUND_LABEL"]


@pytest.mark.parametrize("cron", [ROMAN_CRON, MAIN_CRON])
def test_cron_constants_match_workflow(cron):
    """cron 值在 workflow 与 run_env 各写一份,最容易只改一边。"""
    from pathlib import Path

    yml = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "actor-sync.yml"
    assert f'cron: "{cron}"' in yml.read_text(encoding="utf-8")
