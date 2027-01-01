"""心跳: 公开仓库 60 天无提交会被停用 schedule,这里保证至少每 45 天有一次提交。

每次运行都更新 ``state/heartbeat.json``;若本轮数据没有变化,提交里就只有心跳文件。
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HEARTBEAT = ROOT / "state" / "heartbeat.json"
MAX_IDLE_DAYS = 45


def main() -> int:
    now = datetime.now(UTC)
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    current = {}
    if HEARTBEAT.exists():
        try:
            current = json.loads(HEARTBEAT.read_text(encoding="utf-8"))
        except ValueError:
            current = {}
    last = current.get("updated_at")
    idle_days = None
    if isinstance(last, str):
        try:
            previous = datetime.strptime(last, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
            idle_days = (now - previous).days
        except ValueError:
            idle_days = None
    HEARTBEAT.parent.mkdir(parents=True, exist_ok=True)
    HEARTBEAT.write_text(
        json.dumps(
            {"updated_at": stamp, "last_run": stamp, "previous": last, "idle_days": idle_days},
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"heartbeat: {stamp} (上次 {last}, 间隔 {idle_days} 天, 阈值 {MAX_IDLE_DAYS} 天)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
