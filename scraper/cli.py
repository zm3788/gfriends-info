"""命令行入口。

- ``python -m scraper.cli l1``   只刷新 gfriends 索引(头像、别名)
- ``python -m scraper.cli l2 --limit 100 --sites minnano,wikipedia``  补档案
- ``python -m scraper.cli sync`` 先 L1 再按名单抓一批 L2(CI 用这个)
- ``python -m scraper.cli check`` 校验已落盘的数据
- ``python -m scraper.cli stats`` 只打印现状,不改数据
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

from scraper import aggregate
from tools import actors_store, validate

DEFAULT_SITES = ("wikipedia", "wikidata")
ALL_SITES = ("wikipedia", "wikidata", "javdatabase", "javbus", "minnano", "javdb")


def _print(value: dict) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="scraper.cli", description="gfriends-info 抓取入口")
    parser.add_argument("command", choices=("l1", "l2", "sync", "check", "stats", "probe"))
    parser.add_argument("--limit", type=int, default=0, help="本轮最多处理多少个名字(0=不限)")
    parser.add_argument("--sites", default=",".join(DEFAULT_SITES), help=f"逗号分隔,可选 {','.join(ALL_SITES)}")
    parser.add_argument("--skip-l1", action="store_true", help="sync 时跳过索引刷新")
    parser.add_argument(
        "--script",
        default="",
        help=(
            "按可检索写法只跑某些桶,逗号分隔: "
            f"{','.join(aggregate.SCRIPT_BUCKETS)}; 空=除噪声/多人合串外全要。"
            "kanji/kana 给 minnano 用, roman 给 javdatabase 用"
        ),
    )
    parser.add_argument(
        "--pool",
        choices=(aggregate.POOL_DATA, aggregate.POOL_SEED),
        default=aggregate.POOL_DATA,
        help="工作池来源: data=从已发布数据派生(默认,扩面池+复核池), seed=老的 priority.txt 名单",
    )
    parser.add_argument(
        "--alias-queries",
        type=int,
        default=aggregate.MAX_ALIAS_QUERIES,
        help="主名查不到时最多再用几个别名当检索词(0=只查主名)",
    )
    parser.add_argument(
        "--budget-min",
        type=float,
        default=0,
        help="整轮时间预算(分钟); 到点就收尾写盘, 0=不限。CI 里要比 job 的 timeout-minutes 早收",
    )
    parser.add_argument("--dry-run", action="store_true", help="只打印将要做什么,不写盘")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)
    sites = [site.strip() for site in args.sites.split(",") if site.strip()]
    unknown = [site for site in sites if site not in ALL_SITES]
    if unknown and args.command != "probe":
        parser.error(f"未知站点: {unknown}")
    scripts = tuple(bucket.strip() for bucket in (args.script or "").split(",") if bucket.strip())
    bad = [bucket for bucket in scripts if bucket not in aggregate.SCRIPT_BUCKETS]
    if bad:
        parser.error(f"未知语种桶: {bad}, 可选 {list(aggregate.SCRIPT_BUCKETS)}")
    verbose = not args.quiet

    if args.command == "check":
        try:
            _print(validate.validate())
        except actors_store.DataError as exc:
            print(f"校验失败: {exc}", file=sys.stderr)
            return 1
        return 0

    if args.command == "probe":
        # 探针不进同步链路: 它只回答"这个站能不能用、页面里有没有我们要的字段"
        from scraper import probe as probe_module

        report = probe_module.main([site for site in sites if site != "wikipedia"] or None)
        _print(report)
        aggregate.State().last_run({"command": "probe", **report})
        return 0

    if args.command == "stats":
        try:
            index = actors_store.load_index()
        except actors_store.DataError as exc:
            print(f"没有可用数据: {exc}")
            return 1
        _print(
            {
                "total": index.get("total"),
                "shard_count": index.get("shard_count"),
                "stats": index.get("stats"),
                "updated_at": index.get("updated_at"),
                "bytes": sum(entry["bytes"] for entry in index["shards"]),
            }
        )
        return 0

    if args.dry_run:
        expand, refresh = aggregate.derived_pools()
        pool = aggregate.work_pool(args.pool, scripts)
        names = pool[: args.limit] if args.limit else pool
        _print(
            {
                "dry_run": True,
                "command": args.command,
                "sites": sites,
                "pool_source": args.pool,
                "pool_expand": len(expand),
                "pool_refresh": len(refresh),
                "pool_scripts": list(scripts) or "all",
                "pool_sizes": aggregate.pool_buckets(expand + refresh),
                "pool_usable": len(pool),
                "alias_queries": args.alias_queries,
                "seed_names": len(aggregate.load_names()),
                "would_process": len(names),
                "data_dir": str(actors_store.DATA_DIR),
            }
        )
        return 0

    if args.command in ("l1", "sync") and not args.skip_l1:
        _print(aggregate.sync_l1(verbose=verbose))

    if args.command in ("l2", "sync"):
        state = aggregate.State()
        expand, refresh = aggregate.derived_pools()
        # 语种桶在取名额之前筛: 早期用 --kana-only 事后筛,先取的 --limit 名额被汉字名占满,
        # 一晚上白跑;反过来只筛假名又会把 1.4 万个汉字名永远挡在门外(2027-01-02 实测
        # minnano 按汉字名查,12 抽 6 中)。
        names = aggregate.due_names(state, args.limit or None, pool_source=args.pool, scripts=scripts)
        payload: dict = {
            "command": args.command,
            "sites": sites,
            "pool_source": args.pool,
            "pool_expand": len(expand),
            "pool_refresh": len(refresh),
            "pool_scripts": list(scripts) or "all",
            "pool_sizes": aggregate.pool_buckets(expand + refresh),
            "due_names": len(names),
            "alias_queries": args.alias_queries,
        }
        if not names:
            print("没有到期的名字,跳过 L2")
        else:
            result = asyncio.run(
                aggregate.sync_l2(
                    names,
                    sites,
                    verbose=verbose,
                    alias_limit=args.alias_queries,
                    budget_seconds=args.budget_min * 60 if args.budget_min else None,
                )
            )
            _print(result)
            payload["l2"] = {key: value for key, value in result.items() if key != "errors"}
            payload["errors"] = result.get("errors", [])[:10]
        # 重新读一遍落盘后的状态,否则拿到的还是本轮开始前的站点健康度;
        # 没有到期名字时也写一次 last_run,不然上一轮的诊断会一直挂着,看不出本轮什么都没做
        post = aggregate.State()
        payload["site_health"] = post.sites
        post.last_run(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
