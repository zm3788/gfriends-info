"""每条定时/触发轮到底该跑什么参数: 从事件与输入算出 ``sync`` 的参数。

**为什么要在 Python 里算**：这套映射原先写在 workflow 的 `env:` 表达式里
(`github.event.inputs.sites || (github.event.schedule == '40 3 * * *' && ...)`),
而 `schedule` 事件**没法手动触发** —— 写错了只有等第二天那一轮跑出来才知道。
放到这里就能被 pytest 覆盖: 五种入口(主轮 cron / 罗马字轮 cron / push / 带参手动 / 空参手动)
全部在本地断言一遍。

用法：在 workflow 里把事件信息塞进环境变量, 执行
``python -m tools.round_env >> "$GITHUB_ENV"``, 输出的 ``LIMIT=`` / ``SITES=`` /
``SCRIPT=`` / ``SKIP_L1=`` / ``ROUND_LABEL=`` 供后面的 Sync 步骤直接用。
"""

from __future__ import annotations

import os
import sys
from typing import Mapping

#: 每条 cron 的定义。改 cron 值时必须同步这里 —— 两边对不上就等于没生效
#: 罗马字轮现在是临时的 "55 11"（只为立刻验一次），验完改回 "40 3 * * *"。
ROMAN_CRON = "55 11 * * *"
MAIN_CRON = "10 */6 * * *"

ROMAN_SITES = "javdatabase"
ROMAN_SCRIPT = "roman"
ROMAN_LIMIT = "200"
MAIN_SITES = "wikipedia,wikidata"
MAIN_LIMIT = "400"
PUSH_LIMIT = "30"  # push 只做小批量验收,别把定时该干的活吃在代码提交上

ROUND_MAIN = "主轮(6 小时一次)"
ROUND_ROMAN = "罗马字桶专用轮(每天一次)"
ROUND_PUSH = "push 验收轮"
ROUND_MANUAL = "手动触发"
ROUND_UNKNOWN = "未知触发"


def _env(env: Mapping[str, str], key: str) -> str:
    return (env.get(key) or "").strip()


def resolve(env: Mapping[str, str]) -> dict[str, str]:
    """返回这一轮该用的参数;手动输入永远优先于定时轮默认值。"""
    name = _env(env, "EVENT_NAME")
    cron = _env(env, "EVENT_SCHEDULE")

    if name == "schedule" and cron == ROMAN_CRON:
        limit, sites, script = ROMAN_LIMIT, ROMAN_SITES, ROMAN_SCRIPT
        skip_l1, label = "true", ROUND_ROMAN
    elif name == "schedule" and cron == MAIN_CRON:
        limit, sites, script = MAIN_LIMIT, MAIN_SITES, ""
        skip_l1, label = "false", ROUND_MAIN
    elif name == "push":
        limit, sites, script = PUSH_LIMIT, MAIN_SITES, ""
        skip_l1, label = "false", ROUND_PUSH
    elif name == "schedule":
        # 加了新 cron 却忘了在这里登记: 按主轮跑,但标签说清楚,日志里一眼能看出来
        limit, sites, script = MAIN_LIMIT, MAIN_SITES, ""
        skip_l1, label = "false", f"{ROUND_UNKNOWN}(schedule={cron})"
    else:
        limit, sites, script = MAIN_LIMIT, MAIN_SITES, ""
        skip_l1, label = "false", ROUND_MANUAL

    # 手动触发的输入覆盖默认值(留空则沿用上面算出来的)
    limit = _env(env, "IN_LIMIT") or limit
    sites = _env(env, "IN_SITES") or sites
    script = _env(env, "IN_SCRIPT") or script
    if _env(env, "IN_SKIP_L1").lower() == "true":
        skip_l1 = "true"
    if name == "workflow_dispatch":
        label = ROUND_MANUAL

    return {
        "LIMIT": limit,
        "SITES": sites,
        "SCRIPT": script,
        "SKIP_L1": skip_l1,
        "ROUND_LABEL": label,
        "DRY_RUN": _env(env, "IN_DRY_RUN") or "false",
    }


def main() -> int:
    for key, value in resolve(os.environ).items():
        print(f"{key}={value}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
