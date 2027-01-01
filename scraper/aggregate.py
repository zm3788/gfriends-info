"""聚合与调度: L1 全量索引、L2 按名单补档案、状态与熔断。"""

from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from scraper import sources
from scraper.models import make_record, merge, key_of, normalize_name
from scraper.sources.base import RateLimiter, SourceError
from tools import actors_store

STATE_DIR = actors_store.STATE_DIR
PRIORITY_FILE = actors_store.ROOT / "data" / "seed" / "priority.txt"
EXTRA_FILE = actors_store.ROOT / "data" / "seed" / "extra.txt"
SITE_LIMITERS = {
    "minnano": 1.0,
    "javdb": 0.5,
    "javdatabase": 0.5,
    "avbase": 0.5,
    "javbus": 0.5,
    "wikidata": 2.0,
    "wikipedia": 1.0,
}
#: 失败退避(小时): 连续失败 1/2/3 次及以上
BACKOFF_HOURS = (1, 6, 24, 168)
#: 连续失败到这个次数才真正熔断。只失败一次就封站会挡住偶发超时,
#: 而 WAF 全站 403 这种真实故障几次就够判定了。
SITE_FAIL_THRESHOLD = 3
#: 站点明确回答"没找到这个人"时的重试间隔(天)
MISS_DAYS = 7
#: 档案字段(与 ``actors_store._stats_of`` 同口径): 任一非空即算"有档案"
PROFILE_FIELDS = actors_store.PROFILE_FIELDS
#: 工作池来源
#: - ``data``(默认): 从已发布数据派生 —— 扩面池(无档案)在前,复核池(有档案)在后
#: - ``seed``: 老的固定名单(``priority.txt`` + ``extra.txt``),只在冷启动或手工指定时用
POOL_DATA = "data"
POOL_SEED = "seed"


def _now() -> datetime:
    return datetime.now(UTC)


def _stamp(moment: datetime | None = None) -> str:
    return (moment or _now()).strftime("%Y-%m-%dT%H:%M:%SZ")


def _read_json(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return default


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


class State:
    """``state/actors.json`` + ``state/sites.json`` 的薄封装。"""

    def __init__(self, state_dir: Path = STATE_DIR) -> None:
        self.dir = state_dir
        self.actors_doc = _read_json(state_dir / "actors.json", {"version": 1, "actors": {}})
        self.sites_doc = _read_json(state_dir / "sites.json", {"version": 1, "sites": {}})
        self.actors: dict[str, dict[str, Any]] = self.actors_doc.setdefault("actors", {})
        self.sites: dict[str, dict[str, Any]] = self.sites_doc.setdefault("sites", {})

    def site_ready(self, site: str) -> bool:
        skip_until = self.sites.get(site, {}).get("skip_until")
        if not skip_until:
            return True
        return _now() > datetime.strptime(skip_until, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)

    def site_failed(self, site: str, error: str) -> None:
        entry = self.sites.setdefault(site, {"fail_streak": 0})
        entry["fail_streak"] = int(entry.get("fail_streak", 0)) + 1
        entry["last_error"] = error[:300]
        entry["last_failure"] = _stamp()
        if entry["fail_streak"] >= SITE_FAIL_THRESHOLD:
            hours = BACKOFF_HOURS[min(entry["fail_streak"] - SITE_FAIL_THRESHOLD, len(BACKOFF_HOURS) - 1)]
            entry["skip_until"] = _stamp(_now() + timedelta(hours=hours))
        else:
            entry["skip_until"] = None

    def site_ok(self, site: str) -> None:
        entry = self.sites.setdefault(site, {})
        entry["fail_streak"] = 0
        entry["skip_until"] = None
        entry["last_ok"] = _stamp()

    def due(self, name: str, refresh_days: int = 30) -> bool:
        entry = self.actors.get(name) or {}
        next_due = entry.get("next_due")
        if not next_due:
            return True
        return _now() >= datetime.strptime(next_due, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)

    def record_attempt(self, name: str, ok: bool, fields_hash: str | None) -> None:
        entry = self.actors.setdefault(name, {})
        entry["last_attempt"] = _stamp()
        if ok:
            entry["last_ok"] = _stamp()
            entry["fail_streak"] = 0
            entry["next_due"] = _stamp(_now() + timedelta(days=30))
            if fields_hash:
                entry["fields_hash"] = fields_hash
        else:
            entry["fail_streak"] = int(entry.get("fail_streak", 0)) + 1
            hours = BACKOFF_HOURS[min(entry["fail_streak"] - 1, len(BACKOFF_HOURS) - 1)]
            entry["next_due"] = _stamp(_now() + timedelta(hours=hours))

    def record_miss(self, name: str, days: int = MISS_DAYS) -> None:
        """站点确实回答了,但没这人的资料: 不算失败,只是晚点再问。"""
        entry = self.actors.setdefault(name, {})
        entry["last_attempt"] = _stamp()
        entry["fail_streak"] = 0
        entry["next_due"] = _stamp(_now() + timedelta(days=days))

    def save(self) -> None:
        _write_json(self.dir / "actors.json", self.actors_doc)
        _write_json(self.dir / "sites.json", self.sites_doc)
        # 注意: 不要在这里碰 state/heartbeat.json —— 心跳由 tools/heartbeat.py 单独管,
        # 每轮改写会让提交步骤每轮都有变化,变成纯噪声提交。

    def last_run(self, payload: dict[str, Any]) -> None:
        """把本轮结果写进 ``state/last_run.json``。

        GitHub Actions 的日志需要授权才能下载,所以诊断信息得跟着数据一起提交,
        这样任何人在 raw 上就能看到上一轮到底成没成、卡在哪个站点。
        """
        _write_json(self.dir / "last_run.json", {"at": _stamp(), **payload})


def existing_records() -> dict[str, dict[str, Any]]:
    """读当前已发布的数据;还没有数据时返回空字典(首轮)。"""
    try:
        items = actors_store.unpack()
    except actors_store.DataError:
        return {}
    return {item["key"]: item for item in items}


def sync_l1(verbose: bool = True) -> dict[str, Any]:
    import asyncio

    started = time.monotonic()
    tree = asyncio.run(sources.gfriends.fetch_filetree(verbose=verbose))
    fresh = sources.gfriends.records_from_filetree(tree, verbose=verbose)
    records = existing_records()
    merged, created, updated = sources.gfriends.merge_into(records, fresh)
    index = actors_store.pack(merged)
    return {
        "stage": "l1",
        "records": len(merged),
        "created": created,
        "updated": updated,
        "total": index["total"],
        "seconds": round(time.monotonic() - started, 1),
        "filetree_timestamp": sources.gfriends.filetree_stamp(tree),
    }


def has_kana(name: str) -> bool:
    """名字里是否有日文平假名/片假名。日文站(minnano)按假名检索才有命中。"""
    return any("\u3040" <= char <= "\u30ff" for char in name)


def load_names(limit: int | None = None) -> list[str]:
    """种子名单: ``priority.txt`` 在前,``extra.txt`` 追加;去重保序。

    注意它只是**建库初期的种子**,不再是常规工作池 —— 见 :func:`work_pool`。
    """
    names: list[str] = []
    seen: set[str] = set()
    for path in (PRIORITY_FILE, EXTRA_FILE):
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            name = normalize_name(line)
            if not name or name.startswith("#") or name in seen:
                continue
            seen.add(name)
            names.append(name)
    return names[:limit] if limit else names


def has_profile(item: dict[str, Any]) -> bool:
    """与 ``actors_store._stats_of`` 同口径: 任一档案字段非空即算有档案。"""
    return any(item.get(field) not in (None, "", 0) for field in PROFILE_FIELDS)


#: AllMovies 把多个演员塞进一个字段时留下的痕迹: ``A(B、C)`` / ``A|B`` / ``A/B``。
#: 这种串不是单个演员,拿去搜站一定查无此人,所以排在扩面池最后再跑。
COMPOSITE_PATTERN = re.compile(r"[()（）/|、]")


def _is_composite(name: str) -> bool:
    return bool(COMPOSITE_PATTERN.search(name))


def derived_pools() -> tuple[list[str], list[str]]:
    """从已发布数据派生 ``(扩面池, 复核池)``。

    - 扩面池: 数据里还没有任何档案字段的 key —— 补覆盖率,池子会随着数据补齐而缩小;
    - 复核池: 已有档案的 key —— 定期回看源站字段有没有变化。

    排序: 单人名在前、``A(B、C)`` 这种多人合串在后,同组内按 key 字典序 —— 保证同一份
    数据每次跑出来的顺序一致(批次之间可以断点续跑),同时先跑命中率高的那批。
    """
    expand: list[str] = []
    refresh: list[str] = []
    for key, item in existing_records().items():
        name = item.get("name") or key
        (refresh if has_profile(item) else expand).append(name)
    expand.sort(key=lambda name: (_is_composite(name), name))
    refresh.sort()
    return expand, refresh


def work_pool(pool_source: str = POOL_DATA) -> list[str]:
    """本轮候选名字。

    ``priority.txt`` 的定位是「把基础库快速铺开」的一次性种子。种子抓完之后它就没有
    利用价值了 —— 工作池必须改成从**已发布数据自身**派生,否则会出现两个问题:

    1. 名单榨干后 ``due=0``,循环只会空转,永远不会去看名单之外的人;
    2. 数据里还有上万条无档案的 key 从来没排上过队(priority 只有 3,391 个名字,
       而数据里有 3 万多条记录)。

    只有在数据完全为空(冷启动)或显式指定 ``seed`` 时,才退回种子名单。
    """
    if pool_source == POOL_SEED:
        return load_names()
    expand, refresh = derived_pools()
    if not expand and not refresh:
        return load_names()
    return expand + refresh


def due_names(
    state: "State",
    limit: int | None = None,
    names: list[str] | None = None,
    pool_source: str = POOL_DATA,
) -> list[str]:
    """挑出本轮要处理的名字。

    必须**先筛到期、再截数量**。反过来(先截前 N 个再筛)会让固定的前 N 个人反复被处理,
    其余几千个名字永远轮不到 —— 早期版本的 ``--limit 20`` 就是这个毛病。
    """
    pool = work_pool(pool_source) if names is None else names
    picked = [name for name in pool if state.due(name)]
    return picked[:limit] if limit else picked


def _hash_fields(fields: dict[str, Any]) -> str:
    payload = json.dumps(fields, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:16]


async def _profile_one(
    name: str, site: str, state: State, limiter: RateLimiter
) -> tuple[dict[str, Any] | None, str | None, str]:
    """抓一个站点。

    返回 ``(记录, 错误, 状态)``。状态取 ``record`` / ``none`` / ``error`` / ``breaker``,
    用来区分"站点连不上或被拦"和"站点查了但没这个人" —— 前者不该让这个人背失败次数,
    后者也不该被算成故障。javdb 那种返回 200 却解析不出任何东西的,会落在 ``none`` 上,
    靠这个计数才看得出来。
    """
    if not state.site_ready(site):
        return None, f"{site} 熔断中", "breaker"
    module = getattr(sources, site, None)
    if module is None:
        return None, f"{site} 没有适配器", "error"
    try:
        result = await module.profile(name, limiter)
    except SourceError as exc:
        state.site_failed(site, str(exc))
        return None, str(exc), "error"
    state.site_ok(site)
    if result is None:
        return None, None, "none"
    record = make_record(
        name,
        "wikipedia" if site == "wikipedia" else site,
        fields=result.fields,
        aliases=result.aliases,
        image_urls=result.image_urls,
        provider_id=result.provider_id,
        source_url=result.source_url,
    )
    return record, None, "record"


async def sync_l2(names: list[str], sites: list[str], verbose: bool = True) -> dict[str, Any]:
    """按名单逐人抓档案;每人多站点结果按优先级合并,最后整轮写盘。"""
    started = time.monotonic()
    state = State()
    records = existing_records()
    limiters = {site: RateLimiter(SITE_LIMITERS.get(site, 1.0)) for site in sites}
    stats: dict[str, Any] = {
        "names": len(names),
        "filled": 0,
        "updated": 0,
        "miss": 0,
        "skipped": 0,
        "site_outage": 0,
        "site_failures": 0,
        "sites_detail": {site: {"record": 0, "none": 0, "error": 0, "breaker": 0} for site in sites},
        "errors": [],
    }
    for order, name in enumerate(names, start=1):
        if not state.due(name):
            stats["skipped"] += 1
            continue
        current = records.get(key_of(name))
        results: list[dict[str, Any]] = []
        answered_any = False
        for site in sites:
            record, error, status = await _profile_one(name, site, state, limiters[site])
            stats["sites_detail"][site][status] += 1
            answered_any = answered_any or status in ("record", "none")
            if error:
                stats["site_failures"] += 1
                stats["errors"].append(f"{name}/{site}: {error}"[:200])
            if record:
                results.append(record)
        if not results:
            if answered_any:
                # 站点正常回答,只是没有这个人的资料
                state.record_miss(name)
                stats["miss"] += 1
            else:
                # 全站点故障: 不改这个人的状态,等站点恢复后照常重试
                stats["site_outage"] += 1
            stats["skipped"] += 1
            continue
        merged = current
        for record in results:
            merged = record if merged is None else merge(merged, record)
        assert merged is not None
        records[merged["key"]] = merged
        state.record_attempt(name, ok=True, fields_hash=_hash_fields(results[0].get("fields", {})))
        if current is None:
            stats["filled"] += 1
        else:
            stats["updated"] += 1
        if verbose and order % 25 == 0:
            print(f"  L2 进度 {order}/{len(names)} 新增 {stats['filled']} 更新 {stats['updated']}")
    index = actors_store.pack(list(records.values()))
    state.save()
    stats.update({"stage": "l2", "total": index["total"], "seconds": round(time.monotonic() - started, 1)})
    stats["errors"] = stats["errors"][:20]
    return stats
