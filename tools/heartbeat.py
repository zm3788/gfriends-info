"""心跳: 公开仓库连续 60 天无提交会被 GitHub 停用 schedule。

做法: 只有"仓库最近确实很久没有新提交"时才写 ``state/heartbeat.json``,让 workflow 的提交
步骤有东西可提交。平时数据同步本身就在提交,心跳完全不参与,避免每 6 小时多出一个纯心跳提交。

判断依据是 HEAD 的提交时间(``git log -1``),不是本文件上次写入时间 —— 后者每轮都会被改写,
用它判断等于永远"刚更新过"。
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HEARTBEAT = ROOT / "state" / "heartbeat.json"
#: 距离上次提交超过这个天数才补心跳;留足余量,阈值必须明显小于 GitHub 的 60 天
IDLE_DAYS = 30


def _stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def last_commit_moment() -> datetime | None:
    try:
        output = subprocess.run(
            ["git", "log", "-1", "--format=%ct"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    if not output.isdigit():
        return None
    return datetime.fromtimestamp(int(output), tz=UTC)


def main(force: bool = False) -> int:
    now = datetime.now(UTC)
    last = last_commit_moment()
    idle = (now - last).days if last else None

    if not force and last is not None and idle is not None and idle < IDLE_DAYS:
        print(f"心跳跳过: 仓库 {idle} 天前刚有提交(阈值 {IDLE_DAYS} 天),不需要补活")
        return 0

    HEARTBEAT.parent.mkdir(parents=True, exist_ok=True)
    HEARTBEAT.write_text(
        json.dumps(
            {
                "updated_at": _stamp(now),
                "last_run": _stamp(now),
                "last_commit": _stamp(last) if last else None,
                "idle_days": idle,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"心跳写入: {_stamp(now)}(上次提交 {_stamp(last) if last else '未知'},{idle} 天前)")
    return 0


if __name__ == "__main__":
    sys.exit(main(force="--force" in sys.argv))
