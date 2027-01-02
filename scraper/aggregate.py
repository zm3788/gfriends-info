"""聚合与调度: L1 全量索引、L2 按名单补档案、状态与熔断。"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
import unicodedata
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
#: 站点明确回答"没找到这个人"时的重试间隔(天),按**查空次数**递增:
#: 1 次 30 天、2 次 90 天、3 次 180 天、4 次及以后 365 天(= 冷冻,不再吃配额)。
#: 早期固定 7 天,导致一批确定查不到的名字每 7 天重扫一遍,纯烧预算。
MISS_LADDER = (30, 90, 180, 365)
#: 兼容旧调用点: 默认的那一档
MISS_DAYS = MISS_LADDER[0]
#: 档案字段(与 ``actors_store._stats_of`` 同口径): 任一非空即算"有档案"
PROFILE_FIELDS = actors_store.PROFILE_FIELDS
#: "还缺东西"的判据: 这几项只要缺一项,就值得拿别名再查一遍;全齐的人才停手。
#: 不含 ``overview`` —— 简介来自 wikipedia,别名改写帮不上忙,不该为它反复重查。
COMPLETENESS_FIELDS = ("birthday", "height", "bust", "waist", "hip")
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
    """``state/actors.json`` + ``state/sites.json`` 的薄封装。

    **键一律是数据 ``key``（不是展示名 ``name``）**：记录改名时 ``name`` 会变、``key``
    不变。早先用展示名做键，2027-01-02 实测 15,457 条里有 219 条对不上任何记录 —— 全是
    种子名单里从未入库的名字（``priority.txt`` 写繁體、数据里是日文新字体，``key_of()``
    不做繁简归一，两边就永远不是同一个 key）。迁移脚本见 ``tools/migrate_state_keys.py``。

    每人的状态只存真正被读的三个字段：``last_attempt``（排队用）、``fail_streak``、
    ``next_due``。早先还写 ``fields_hash`` 与 ``last_ok``，全仓没有任何地方读，纯占体积。
    """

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

    def last_attempt(self, key: str) -> str:
        """上次什么时候试过这个人;没试过返回空串(排序时排最前)。"""
        return (self.actors.get(key) or {}).get("last_attempt") or ""

    def due(self, key: str) -> bool:
        entry = self.actors.get(key) or {}
        next_due = entry.get("next_due")
        if not next_due:
            return True
        return _now() >= datetime.strptime(next_due, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)

    def record_attempt(self, key: str, ok: bool) -> None:
        entry = self.actors.setdefault(key, {})
        entry["last_attempt"] = _stamp()
        if ok:
            entry["fail_streak"] = 0
            entry["next_due"] = _stamp(_now() + timedelta(days=30))
        else:
            entry["fail_streak"] = int(entry.get("fail_streak", 0)) + 1
            hours = BACKOFF_HOURS[min(entry["fail_streak"] - 1, len(BACKOFF_HOURS) - 1)]
            entry["next_due"] = _stamp(_now() + timedelta(hours=hours))

    def record_miss(self, key: str, days: int | None = None) -> None:
        """站点确实回答了,但没这人的资料: 不算失败,只是晚点再问。

        查空要**留记忆**: 早期只把 ``next_due`` 推到 +7 天、``fail_streak`` 清零,结果同一批
        查不到的名字每 7 天被无条件重扫一遍,永远零收益(扩面池里有 4 千多个这种)。
        现在按查空次数拉长冷却,次数到顶就冷冻一年(见 ``MISS_LADDER``)。
        """
        entry = self.actors.setdefault(key, {})
        entry["last_attempt"] = _stamp()
        entry["fail_streak"] = 0
        misses = int(entry.get("miss_count", 0)) + 1
        entry["miss_count"] = misses
        wait = days if days is not None else MISS_LADDER[min(misses, len(MISS_LADDER)) - 1]
        entry["miss_days"] = wait
        entry["next_due"] = _stamp(_now() + timedelta(days=wait))

    def prune(self, valid_keys: set[str]) -> int:
        """删掉数据与种子名单里都不存在的键,返回删了几条。

        数据与种子名单里都没有的键留着没有任何用处（删记录、改名、手工清理后都会留下），
        不清就会一直涨;种子名单里的名字不算孤儿 —— 它们还要被重试,只是暂时没入库。
        """
        orphans = [key for key in self.actors if key not in valid_keys]
        for key in orphans:
            del self.actors[key]
        return len(orphans)

    def keep_sites(self, active: "list[str] | tuple[str, ...] | set[str]") -> int:
        """只留本轮实际参与抓取的站点,返回删掉几条。

        ``sites.json`` 是**运行时熔断状态**,不是站点审计历史: 某站的失败次数与
        ``skip_until`` 只在"这一站还在用"时才有意义。留着不在本轮集合里的条目会把
        不同运行方式的记录混在一起 —— 本机用 ``--sites minnano`` 跑一轮,``minnano``
        的 ``last_ok`` 就会写在 CI 从来没成功过的条目旁边,``fail_streak`` 还被清零,
        看状态文件会以为"CI 里 minnano 是好的"。
        """
        stale = [site for site in self.sites if site not in set(active)]
        for site in stale:
            del self.sites[site]
        return len(stale)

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


def needs_more(item: dict[str, Any] | None) -> bool:
    """档案还缺关键项(生日/身高/三围)时返回 True。

    别名追问看这个,不看 :func:`has_profile`: 一个人有生日但三围全空,正是别名
    (旧芸名、改名前的写法)能补上的典型情形。
    """
    item = item or {}
    return any(item.get(field) in (None, "", 0) for field in COMPLETENESS_FIELDS)


def has_profile(item: dict[str, Any]) -> bool:
    """与 ``actors_store._stats_of`` 同口径: 任一档案字段非空即算有档案。"""
    return any(item.get(field) not in (None, "", 0) for field in PROFILE_FIELDS)


#: AllMovies 把多个演员塞进一个字段时留下的痕迹: ``A(B、C)`` / ``A|B`` / ``A/B``。
#: 这种串不是单个演员,拿去搜站一定查无此人,所以排在扩面池最后再跑。
COMPOSITE_PATTERN = re.compile(r"[()（）/|、]")

#: 名字里**允许出现**的字符: 任何语言的字母与组合符号(含假名/汉字/泰文声调符)、空格、中点、连字符。
#: 之外还有残留(数字、标点、♡☆ 这类装饰符)就当文件名噪声 —— 用白名单而不是罗列"坏字符",
#: 是因为坏字符永远列不全(gfriends 的写法五花八门)。
_NAME_EXTRA = set(" \u3000・･-")
#: 极少数没有数字却明显不是人名的串
_NOISE_WORDS = ("BOX",)
_HAN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
_LATIN = re.compile(r"[A-Za-z]")

#: 名字的"可检索写法"分桶。不同桶能用的站点完全不同,所以池子要能按桶排:
#: - ``kana``  含假名 —— 日文站(minnano)最认这种写法,命中率最高;
#: - ``kanji`` 纯汉字 —— minnano 按汉字名也能查(2027-01-02 实测 12 抽 6 中);
#: - ``roman`` 纯拉丁 —— 只有 javdatabase 这类罗马字 slug 的站能查;
#: - ``mix``   汉字+拉丁混排 —— 哪一站都不好使,留着只为复核池不丢人;
#: - ``other`` 其它(泰文等)。
#: ``noise`` 不是桶而是"出池"标记,见 :func:`is_noise`。
SCRIPT_BUCKETS = ("kana", "kanji", "roman", "mix", "other")
NOISE_BUCKET = "noise"


def _is_composite(name: str) -> bool:
    return bool(COMPOSITE_PATTERN.search(name))


def _is_name_char(char: str) -> bool:
    """字母或组合符号(泰文声调符这类)才算名字字符;数字、标点、装饰符都不算。"""
    if char in _NAME_EXTRA:
        return True
    return unicodedata.category(char)[0] in ("L", "M")


def is_noise(name: str) -> bool:
    """名字是不是"查也无用"的噪声或多人合串 —— 这种不该进工作池。

    判据: 出现任何非名字字符(数字/标点/♡☆ 等)就是噪声。
    注意**不要**按"ちゃん/さん"这类尊称剔(`あみちゃん`、`てんしちゃん` 是真条目,上一轮
    minnano 就是靠这些名字命中入库的),也**不要**剔中点:`アテナ・ファリス` 这类外国人名
    音译就是带 `・` 的写法,站点同样能查到。
    """
    if _is_composite(name):
        return True
    if any(not _is_name_char(char) for char in name):
        return True
    upper = name.upper()
    return any(word in upper for word in _NOISE_WORDS)


def name_script(name: str) -> str:
    """按可检索写法分桶,见 ``SCRIPT_BUCKETS``;``noise`` 表示该出池。

    注意 ``kanji`` 桶**不是**"中文译名": 数据里的纯汉字名绝大多数是 gfriends 头像名
    (日文写法,如 `一之瀬瞳`),这些在日文站能查到;真正的中文译名只占极少数。
    """
    if is_noise(name):
        return NOISE_BUCKET
    if has_kana(name):
        return "kana"
    han = bool(_HAN.search(name))
    latin = bool(_LATIN.search(name))
    if han and latin:
        return "mix"
    if han:
        return "kanji"
    if latin:
        return "roman"
    return "other"


#: 主名查不到时,再拿几个别名当检索词。别名的来源是 gfriends 同一个 key 的其它文件名
#: (同一个人换了写法),不是别的人,所以可以放心当检索词用。
MAX_ALIAS_QUERIES = 2
#: 别名太长基本是描述而不是名字,丢掉
ALIAS_MAX_LEN = 24
_LATIN_NAME = re.compile(r"[A-Za-z0-9 .'\u2019\-]+")


def _script_rank(text: str) -> int:
    """检索词的字体优先级: 假名(日文站能查) > 罗马字(英文/日文 wiki 能查) > 汉字/其它。

    中文译名在这些站基本查不到,所以排在最后 —— 前面两种写法都试过了才轮到它。
    """
    if has_kana(text):
        return 0
    if _LATIN_NAME.fullmatch(text):
        return 1
    return 2


def alias_queries(name: str, item: dict[str, Any] | None = None, limit: int = MAX_ALIAS_QUERIES) -> list[str]:
    """除主名之外还要试的检索词。

    只挑"换一种写法"的别名: 多人合串(``A(B、C)``)、带年份、过长、与主名重复的都丢掉。
    顺序按 :func:`_script_rank`,同组内字典序 —— 保证同样的数据每次跑出来顺序一致。
    """
    if limit <= 0:
        return []
    raw = (item or {}).get("aliases") or []
    picked: list[str] = []
    seen = {name}
    for alias in sorted((normalize_name(alias) for alias in raw), key=lambda a: (_script_rank(a), a)):
        if not alias or alias in seen:
            continue
        if not 2 <= len(alias) <= ALIAS_MAX_LEN:
            continue
        if _is_composite(alias) or re.search(r"\d{4}", alias):
            continue
        seen.add(alias)
        picked.append(alias)
        if len(picked) >= limit:
            break
    return picked


def query_chain(
    name: str, item: dict[str, Any] | None = None, alias_limit: int = MAX_ALIAS_QUERIES
) -> list[str]:
    """本轮为一个人准备的检索词: 主名在前,别名按字体优先级跟在后面。"""
    return [name] + alias_queries(name, item, alias_limit)


def hints_of(name: str, item: dict[str, Any] | None = None) -> list[str]:
    """给适配器做"同名不同写法"匹配用的别名;不产生额外请求,所以多给几个。"""
    return alias_queries(name, item, limit=4)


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


def pool_buckets(names: list[str]) -> dict[str, int]:
    """把池子按可检索写法数一遍: 给 payload / dry-run 看"这池子现在长什么样"。"""
    counts: dict[str, int] = {**{bucket: 0 for bucket in SCRIPT_BUCKETS}, NOISE_BUCKET: 0}
    for name in names:
        counts[name_script(name)] = counts.get(name_script(name), 0) + 1
    return counts


def filter_pool(names: list[str], scripts: "tuple[str, ...] | list[str]" = ()) -> list[str]:
    """按语种桶从池子里挑人: ``scripts`` 为空表示"除噪声外全要"。

    过滤要发生在**取名额之前** —— 否则 ``--limit`` 会被查不到的桶先占满。
    """
    if scripts:
        wanted = {bucket.strip() for bucket in scripts if bucket.strip()}
        return [name for name in names if name_script(name) in wanted]
    return [name for name in names if not is_noise(name)]


def work_pool(pool_source: str = POOL_DATA, scripts: "tuple[str, ...] | list[str]" = ()) -> list[str]:
    """本轮候选名字。

    ``priority.txt`` 的定位是「把基础库快速铺开」的一次性种子。种子抓完之后它就没有
    利用价值了 —— 工作池必须改成从**已发布数据自身**派生,否则会出现两个问题:

    1. 名单榨干后 ``due=0``,循环只会空转,永远不会去看名单之外的人;
    2. 数据里还有上万条无档案的 key 从来没排上过队(priority 只有 3,391 个名字,
       而数据里有 3 万多条记录)。

    只有在数据完全为空(冷启动)或显式指定 ``seed`` 时,才退回种子名单。
    噪声与多人合串永远不进池(见 :func:`filter_pool`)。
    """
    if pool_source == POOL_SEED:
        return filter_pool(load_names(), scripts)
    expand, refresh = derived_pools()
    if not expand and not refresh:
        return load_names()
    return filter_pool(expand + refresh, scripts)


def due_names(
    state: "State",
    limit: int | None = None,
    names: list[str] | None = None,
    pool_source: str = POOL_DATA,
    scripts: "tuple[str, ...] | list[str]" = (),
) -> list[str]:
    """挑出本轮要处理的名字。

    必须**先筛到期、再截数量**。反过来(先截前 N 个再筛)会让固定的前 N 个人反复被处理,
    其余几千个名字永远轮不到 —— 早期版本的 ``--limit 20`` 就是这个毛病。

    到期之后还要**按上次尝试时间升序**排: 扩容池按名字字典序,"某某"这类排在最前的
    人如果一直查不到,退避 1 小时后又会到期,仍排在原地 —— 每轮都把 ``--limit`` 的
    配额吃在队首几个人身上,后面从没试过的永远排不上。没试过的(空串)排最前,
    其次是搁置最久的,刚失败完的退到队尾。排序稳定,同时间的人保持池内次序。
    """
    pool = work_pool(pool_source, scripts) if names is None else names
    picked = [name for name in pool if state.due(name)]
    picked.sort(key=state.last_attempt)
    return picked[:limit] if limit else picked


async def _profile_one(
    name: str,
    site: str,
    state: State,
    limiter: RateLimiter,
    hints: list[str] | None = None,
    dropped: list[str] | None = None,
) -> tuple[dict[str, Any] | None, str | None, str]:
    """抓一个站点。

    返回 ``(记录, 错误, 状态)``。状态取 ``record`` / ``none`` / ``error`` / ``breaker``,
    用来区分"站点连不上或被拦"和"站点查了但没这个人" —— 前者不该让这个人背失败次数,
    后者也不该被算成故障。javdb 那种返回 200 却解析不出任何东西的,会落在 ``none`` 上,
    靠这个计数才看得出来。

    ``hints`` 是同一个人的别名(同主名不同写法), 让适配器在结果列表里多认几种写法。
    """
    if not state.site_ready(site):
        return None, f"{site} 熔断中", "breaker"
    module = getattr(sources, site, None)
    if module is None:
        return None, f"{site} 没有适配器", "error"
    try:
        result = await module.profile(name, limiter, hints=hints or ())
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
        dropped=dropped,
    )
    return record, None, "record"


async def sync_l2(
    names: list[str],
    sites: list[str],
    verbose: bool = True,
    alias_limit: int = MAX_ALIAS_QUERIES,
    budget_seconds: float | None = None,
) -> dict[str, Any]:
    """按名单逐人抓档案;每人多站点结果按优先级合并,最后整轮写盘。

    检索词的用法: **主名先查**,主名在本轮所有站点都查不到时,再拿别名(同一个人换
    写法,常见的是旧芸名)当检索词补一到两次。只对"档案还缺关键项"的人这么做(见
    :func:`needs_more`)—— 生日、身高、三围全齐的人再追问别名只是白花时间。

    站点之间**并发**抓: 各站域名与限速器都独立,串行 await 等于把每人 4–6 秒的耗时
    原样叠加。人之间仍然串行,这样每站的限速器节奏不变。

    ``budget_seconds`` 给整轮设时间预算: 到点就收尾并照常写盘。整轮只有最后一次
    ``pack()``,若被 CI 的 ``timeout-minutes`` 直接杀掉,抓到的全丢 —— 预算要比
    job 超时早一点,把"已抓到的先存下来"这件事做实。
    """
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
        "alias_attempts": 0,
        "alias_hits": 0,
        # 适配器自己崩了(解析 bug、读超时)的站次数: 算错误,但不算站点故障,别让它触发熔断
        "crashed": 0,
        # 写入前被 clean_field 丢掉的脏值(如 birthday=1901-00-00): 只在摘要里露出来,不进数据
        "dropped_values": 0,
        "sites_detail": {site: {"record": 0, "none": 0, "error": 0, "breaker": 0, "crashed": 0} for site in sites},
        "errors": [],
    }
    dropped: list[str] = []
    deadline = started + budget_seconds if budget_seconds else None
    for order, name in enumerate(names, start=1):
        if deadline is not None and time.monotonic() > deadline:
            stats["budget_exhausted"] = True
            break
        current = records.get(key_of(name))
        # 状态一律用数据 key: 展示名会随改名变, key 不变
        state_key = (current or {}).get("key") or key_of(name)
        if not state.due(state_key):
            stats["skipped"] += 1
            continue
        hints = hints_of(name, current)
        # 档案还缺关键项的人才值得用别名再查一遍(见 needs_more)
        queries = query_chain(name, current, alias_limit) if (current and needs_more(current)) else [name]
        results: list[dict[str, Any]] = []
        answered_any = False
        for query_index, query in enumerate(queries):
            if query_index:
                stats["alias_attempts"] += 1
            query_results: list[dict[str, Any]] = []
            outcomes = await asyncio.gather(
                *(_profile_one(query, site, state, limiters[site], hints, dropped) for site in sites),
                # 一个适配器抛非 SourceError 的异常(解析崩、httpx 读超时)不能把整轮带走:
                # 整轮只有最后一次 pack(),异常冒出来等于这一轮抓到的全丢。
                return_exceptions=True,
            )
            for site, outcome in zip(sites, outcomes):
                if isinstance(outcome, BaseException):
                    record, error, status = None, f"{type(outcome).__name__}: {outcome}", "crashed"
                    stats["crashed"] += 1
                else:
                    record, error, status = outcome
                stats["sites_detail"][site][status] += 1
                answered_any = answered_any or status in ("record", "none")
                if error:
                    stats["site_failures"] += 1
                    stats["errors"].append(f"{query}/{site}: {error}"[:200])
                if record:
                    query_results.append(record)
            if query_results:
                if query_index:
                    stats["alias_hits"] += 1
                results = query_results
                break
        if not results:
            if answered_any:
                # 站点正常回答,只是没有这个人的资料
                state.record_miss(state_key)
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
        state.record_attempt(state_key, ok=True)
        if current is None:
            stats["filled"] += 1
        else:
            stats["updated"] += 1
        if verbose and order % 25 == 0:
            print(f"  L2 进度 {order}/{len(names)} 新增 {stats['filled']} 更新 {stats['updated']}")
    # 收尾顺手清孤儿: 数据与种子名单里都没有的 key 留着没用
    pruned = state.prune(set(records) | {key_of(seed) for seed in load_names()})
    # 站点健康只留本轮参与抓取的站点: 换站点集合(本地 minnano / 手工指定)后旧条目清掉,
    # 免得"某站最近是好的"这类结论混着本地与 CI 的历史
    stale_sites = state.keep_sites(sites)
    index = actors_store.pack(list(records.values()))
    state.save()
    stats.update(
        {
            "stage": "l2",
            "total": index["total"],
            "shards_written": index.get("shards_written"),
            "state_pruned": pruned,
            "stale_sites": stale_sites,
            "seconds": round(time.monotonic() - started, 1),
            "dropped_values": len(dropped),
            "dropped_samples": sorted(set(dropped))[:5],
        }
    )
    stats["errors"] = stats["errors"][:20]
    return stats
