"""把上一轮 ``state/last_run.json`` 摊成一份摘要,给 CI 的 step summary 看。

为什么单独做: 这些指标(`budget_exhausted`、`crashed`、`state_pruned`、`shards_written`、
站点故障)以前只躺在 payload JSON 里,workflow 既不 warning 也不进 summary ——
预算耗尽、某站适配器崩了、一轮什么都没写进去,页面上都是绿的。

用法：

```powershell
uv run python -m tools.round_summary              # markdown 摘要(给 $GITHUB_STEP_SUMMARY)
uv run python -m tools.round_summary --warnings   # 只输出 ::warning:: 注解
```
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from tools.actors_store import STATE_DIR

LAST_RUN = STATE_DIR / "last_run.json"


def load(path: Path = LAST_RUN) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def warnings_of(payload: dict[str, Any]) -> list[str]:
    """挑出需要人看的异常。空轮次(没有片变化)不算异常,那是正常结果。"""
    l2 = payload.get("l2") or {}
    out: list[str] = []
    if l2.get("budget_exhausted"):
        out.append(f"预算用尽: 只跑了 {l2.get('names', 0) - l2.get('skipped', 0)}/{l2.get('names', 0)} 个名字,剩下的留给下一轮")
    if l2.get("crashed"):
        out.append(f"有适配器抛异常 {l2['crashed']} 次(不触发熔断,但要去日志里看栈)")
    if l2.get("site_outage"):
        out.append(f"全站故障 {l2['site_outage']} 人,这些人没记失败次数,等站点恢复会重试")
    if (l2.get("dropped_values") or 0) > 20:
        # 零星脏值是站点常态;一轮二十条以上,多半是某个适配器改了内容格式,值得看一眼
        out.append(
            f"脏值过滤 {l2['dropped_values']} 处字段值被判非法丢弃"
            f"(样本: {', '.join(l2.get('dropped_samples') or []) or '-'}),像适配器解析变了"
        )
    for line in (l2.get("errors") or [])[:5]:
        out.append(f"错误: {line}")
    return out


def render(payload: dict[str, Any]) -> str:
    l2 = payload.get("l2") or {}
    sites = payload.get("site_health") or {}
    lines = [
        "### 本轮抓取",
        "",
        f"- 时间: {payload.get('at', '?')}，站点: {', '.join(payload.get('sites') or []) or '?'}",
        f"- 名册: 到期 {payload.get('due_names', '?')} / 扩面池 {payload.get('pool_expand', '?')} / 复核池 {payload.get('pool_refresh', '?')}",
    ]
    if l2:
        lines += [
            f"- 处理: {l2.get('names', 0)} 个名字，填充 {l2.get('filled', 0)}，更新 {l2.get('updated', 0)}，"
            f"没资料 {l2.get('miss', 0)}，跳过 {l2.get('skipped', 0)}",
            f"- 写盘: {l2.get('shards_written', '?')} 片，清孤儿 {l2.get('state_pruned', 0)} 条，"
            f"别名检索 {l2.get('alias_attempts', 0)} 次 / 命中 {l2.get('alias_hits', 0)}",
        ]
        if l2.get("stale_sites"):
            lines.append(f"- 站点状态: 清掉 {l2['stale_sites']} 个不在本轮的站点（只留本轮参与抓取的）")
        if l2.get("dropped_values"):
            samples = ", ".join(l2.get("dropped_samples") or []) or "-"
            lines.append(f"- 脏值过滤: {l2['dropped_values']} 处字段值入库前被判非法丢弃（样本: {samples}）")
        detail = l2.get("sites_detail") or {}
        for site, counts in detail.items():
            lines.append(
                f"  - {site}: 命中 {counts.get('record', 0)} / 无此人 {counts.get('none', 0)} / "
                f"错误 {counts.get('error', 0)} / 熔断 {counts.get('breaker', 0)} / 崩溃 {counts.get('crashed', 0)}"
            )
    broken = [name for name, health in sites.items() if health.get("skip_until")]
    if broken:
        lines.append(f"- 熔断中: {', '.join(broken)}")
    warn = warnings_of(payload)
    if warn:
        lines += ["", "**需要注意**：", *[f"- {line}" for line in warn]]
    if (l2.get("shards_written") in (0, None)) and not warn:
        lines += ["", "本轮没有片变化（数据未变），属于正常结果。"]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tools.round_summary", description="上一轮抓取摘要")
    parser.add_argument("--warnings", action="store_true", help="只输出 ::warning:: 注解")
    parser.add_argument("--state", type=Path, default=LAST_RUN, help="last_run.json 路径")
    args = parser.parse_args(argv)

    payload = load(args.state)
    if not payload:
        if args.warnings:
            print("::warning::没有 state/last_run.json，本轮可能没跑起来")
        else:
            print("### 本轮抓取\n\n没有 `state/last_run.json`，无法给出摘要。")
        return 0
    if args.warnings:
        for line in warnings_of(payload):
            print(f"::warning title=抓取异常::{line}")
    else:
        print(render(payload))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
