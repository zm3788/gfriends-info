# 数据服务日志

按发生顺序记录 gfriends-info 数据侧的落地事实、实测结论与踩过的坑。README 只保留方案与当前口径（数据规模与字段填充率见 README §5.2、§5.4），过程性的数字与结论都放这里，避免 README 越写越长。

## 2027-01-01 首版落地

**首版数据**：`data/Actors/index.json` + `shard-00..47.json`，32,555 条，合计 20,157,500 B（19.2 MiB），单片约 380–470 KiB。
`python -m tools.validate` 通过；`pytest` 15 项通过。

**从 Filetree 到记录的实测口径**：

| 步骤 | 数量 |
|---|---:|
| `Filetree.json` 叶子（头像条目） | 107,768 |
| 唯一目标文件名 | 34,445 |
| 名字过短被跳过（`MIN_NAME_LEN=2`） | 68 |
| 按"基本名"归并后入库 | 32,555 |

**名字归一规则**（`scraper/models.py`）：

- 去 `AI-Fix-` 前缀（这是文件名的图像处理标记，不是人名）。
- 只有带分隔符的编号才剥：`桐谷まつり-131.jpg` → `桐谷まつり`（这类名字有 1,544 个）。
- 不带分隔符的尾数**不剥**：`Misaki19`、`ラブデジ9`、`屑男BOX3` 这类 28 个名字原样保留 —— 它们可能是真名或系列名，剥掉会把不同的人并成一个 key。
- 展示名优先取"与 key 一致"的写法；带编号的旧写法进 `aliases`。

**头像 URL**：jsDelivr（`cdn.jsdelivr.net/gh/gfriends/gfriends@master/Content/...`）为主，raw GitHub 写进 `source_urls` 作备用。首版实测（2027-01-01）jsDelivr 可取（HEAD 200）、raw 在同一网络下超时，所以顺序不能反。每人最多留 4 张。

**踩过的坑**：

1. 先按"任意尾数都剥"实现，结果 `演员0000`/`演员0010` 这种编号被剥成同一个 key，`pack()` 直接报重复 key —— 说明这条规则对真名同样有破坏性，遂收紧为"必须带分隔符"。
2. 首版数据用旧规则生成过一遍，重跑时 `merge()` 把旧名（`葵-1`）当新别名并进新记录，`validate` 报"aliases 不应包含 name 本身"。修法：`merge()` 允许"新名与 key 一致"时接管展示名、旧名退进别名，然后重建数据。

**仓库与线上校验**：仓库 `zm3788/gfriends-info` 为**公开**仓，`main` 首次推送 `23d3ba0`，78 个文件、约 19.5 MB。

`tools/verify_published.py` 按客户端方式走 HTTP 复核通过：

```text
index: 6339B schema=1 shards=48 total=32555
48 片全部校验通过: total=32555 keys=32555 raw 备用地址=200
```

即线上 48 片的 `bytes`/`sha256`/`count` 与 `index.json` 完全一致、`key` 无重复、桶归属正确 —— 也顺带证明 `.gitattributes` 的 `eol=lf` 生效（换成 CRLF 会立刻 sha256 不符）。

公开仓还有个附带好处：Actions 对公开仓库的标准 runner **不计分钟数**，恢复定时抓取时不会挤占账号额度。

## 2027-01-02 图片域名纠错

**纠正 2027-01-01 的错误结论**：当天一度测得 `cdn.jsdelivr.net`、`fastly.jsdelivr.net`、`raw.githubusercontent.com` 全部超时，据此写成"只有 gcore 可用"，**这个结论不可复现，已作废**。同一台机器重测：DNS 与 TCP 443 全部正常（cdn 与 gcore 同为 Cloudflare 的 104.16.179–180.112，raw 为 185.199.108–111.133），`curl_cffi`（chrome 指纹）与 PowerShell 两种客户端访问 cdn/gcore/raw 均 200，随机抽 40 条 `image_urls` 40/40 返回 200，平均约 0.8 秒/张。

真正值得注意的是**跳转**：jsDelivr 对 gfriends 的部分图片不亲自出图，而是 301 到 raw ——

```text
GET https://cdn.jsdelivr.net/gh/gfriends/gfriends@master/Content/y-Minnano/AI-Fix-AYUMI.jpg
→ 301, Location: https://raw.githubusercontent.com/gfriends/gfriends/master/Content/y-Minnano/AI-Fix-AYUMI.jpg
```

同一时刻 `Filetree.json`（6.5 MB）、`README.md` 等文件是直出 200，那张 JPG 用 HEAD 请求也返回 200。也就是说 jsDelivr 的行为按文件而异、HEAD 与 GET 还不一致，**"jsDelivr 为主"在图片上并不成立，至少要有一部分图片最终落在 raw**。所以：客户端必须能跟随 301（不能假设 jsDelivr 一定自己缓存图片），`image_urls` 无需改动。

同一时期 `tools/verify_published.py` 默认走 raw 会超时，只有 `gcore.jsdelivr.net` 可用（1.1 秒），可钉 commit 复核：

```text
https://gcore.jsdelivr.net/gh/zm3788/gfriends-info@<commit-sha>/data/Actors/index.json
```

## 2027-01-02 覆盖率冲刺（minnano 本地补档案）

**战果快照**（当轮结束时的数字，当前口径以 README §5.2 为准）：

| 项 | 当时的值 |
|---|---|
| 记录数 / 分片 | 32,702 / 48（每片 611–734 条） |
| raw 总计 | 23,766,909 B ≈ 22.7 MiB（gzip 合计 2,374,122 B ≈ 2.27 MiB） |
| `stats` | `with_profile=10,449`、`with_avatar=32,555`、`with_alias=9,996` |
| `updated_at` | `2027-01-01T17:25:33Z` |
| 工作池 | 扩面池 22,253（假名部分已抓完，剩全非假名）、复核池 10,449 |
| 单测 | 38 项（`tests/` 7 个文件：actors_store / generic / new_sources / sync_behavior / minnano / work_pool） |
| 本地补档案 | 136 批 / 13,317 个假名 / 回滚 0 批 / 命中率 66.4% / 单批 190–255 秒 |

`with_profile` 从 1,611 升到 10,449，13 小时跑完。本地 `python -m tools.validate` 通过、`pytest` 38 项通过。

`tools/verify_published.py` 的历史输出（2027-01-01 06:25，`with_profile` 当时还是 510，留作对照）：

```text
取数地址: https://raw.githubusercontent.com/zm3788/gfriends-info/main/data/Actors
index: 6341B schema=1 shards=48 total=32579
updated_at: 2027-01-01T06:25:04Z stats={'with_profile': 510, 'with_avatar': 32555, 'with_alias': 432}
48 片全部校验通过: total=32579 keys=32579
jsDelivr 参考: updated_at=2027-01-01T03:40:10Z(分支缓存会滞后,只可用于按 commit 固定的地址)
```

即线上 48 片的 `bytes`/`sha256`/`count` 与 `index.json` 完全一致、`key` 无重复；jsDelivr `@main` 当时仍停在 `03:40` 的旧版本，印证了 README §3.1 的结论。

自动补档案的节奏：

- 这一段期间 Actions 的定时与 push 触发是停用的，`wikipedia,wikidata` 只有手动 dispatch 才会跑（2027-01-02 晚些时候已恢复定时）；
- 覆盖率这轮是靠本地 minnano 打的：136 批 × 100 个假名，每批 `validate` → commit → push，回滚 0 批；
- minnano 拿到的生日/三围在字段优先级里高于 wikipedia，将来恢复 CI 也不会被覆盖；
- 假名部分已抓完，扩面池剩下的 key 全是中文译名/罗马字名，minnano 查不到。

工作池从数据派生（README §6.3），所以本地跑的就是「数据里还没档案的人」，不再围着 3,391 个种子名字转。

## 2027-01-02 恢复定时抓取

- `schedule` 重新启用：`cron: "10 */6 * * *"`（UTC 整点后第 10 分钟 → 北京时间 02:10 / 08:10 / 14:10 / 20:10），一轮 `--limit 400`、站点 `wikipedia,wikidata`。
- `push` 触发同日放开：只在 `scraper/**`、`tools/**`、`tests/**`、`pyproject.toml`、workflow 自身改动时跑 30 个名字做验收；路径里没有 `data/`，数据与文档提交不会自触发。放开的前提是本机不再跑批量补档案，抢 `data/` 提交的冲突已消失。
- 心跳随每轮一起跑（`tools/heartbeat.py`，距上次提交超过 30 天才写 `state/heartbeat.json`），用来防公开仓 60 天无活动被 GitHub 自动停 `schedule`；心跳只能预防，被停了仍需人工去 Actions 页面启用。
- 错峰用固定分钟偏移而不是随机 `sleep`：同样避开整点高峰，但触发时间可预期、不额外占计费时长（公开仓标准 runner 本来不计分钟）。


## 2027-01-02 别名接进检索

**问题**：抓档案只拿 `name` 去搜，别名仅用于合并去重与回填。可一个人在源站可能只以另一种写法出现（旧芸名、改名前的名字），只查主名等于直接放弃。

**改动**（`scraper/sources/base.py` 新增 `name_matches()`，`aggregate.py` 新增 `alias_queries() / query_chain() / hints_of() / needs_more()`，`cli.py` 新增 `--alias-queries`，默认 2）：

- 匹配线索：所有适配器 `profile(name, limiter, hints=())` 统一签名，`hints` 是这个人全部别名。`minnano` / `javdatabase` / `javdb` 在结果列表里除主名外也认别名，零额外请求。主名对上的条目永远优先（`_pick` 按 `(是否主名, 重合度)` 排序）—— 第一版只按重合度排，结果别名那条更旧的稀疏条目把主名的大页挤掉了，实测才改过来。
- 备用检索词：主名在本轮所有站点都零结果、且档案还缺关键项（`birthday` / `height` / `bust` / `waist` / `hip` 任一为空）时，再按「假名 > 罗马字 > 汉字」拿别名搜，最多 `--alias-queries` 个。档案已齐的人不追问。
- `--kana-only` 的筛选条件从"主名带假名"放宽到"主名或别名带假名"。

**实测**（本机 minnano，10 个「三围不全 + 别名带假名」的样本，A/B 各跑一轮，数据目录隔离在临时目录）：改前合计补出 56 个字段、改后 61 个；唯一差别是 `三浦歩美`（原只有生日，靠别名 `愛弓りょう` 的标签被认出主条目，补上身高 167、胸腰臀 90/58/85、G 罩杯）。这批样本里备用检索词发了 2 次、命中 0 次；单点探测时别名直接当检索词是能命中的，所以两层都留着。

**范围提醒**：扩面池 22,253 个 key 里只有 113 个有别名、其中只有 2 个的别名与主名不同字体，所以别名检索基本救不了扩面池 —— 覆盖率真正的瓶颈仍是「CI 侧能按中文名/罗马字检索的源」这一个（见 README §6.3 与 §10）。这条改动主要收益在复核池：10,449 个有档案的 key 里 3,993 个带不同字体别名、1,925 个三围不全。

## 2027-01-02 一轮任务的四项改造（写盘成本 / 排队公平 / 并发与预算 / 状态口径）

**为什么动**：定时跑起来以后，四条成本开始互相拖累 —— 每轮无条件重写 48 片、失败者 1 小时后
凭字典序插回队首、站点串行把一轮拖到超 job 时限、状态文件里一半字段没人读还挂着对不上数据的键。

1. **只写内容变了的片**（`tools/actors_store.py`）：`_atomic_write(..., skip_if_same=True)` 先与
   磁盘旧文件逐字节比较，相同就跳过；`pack()` 累计真正落盘的片数进 `index.json` 的
   `shards_written`。实测 32,702 条：空目录首写 48 片 243 ms；原地再写 0 片 187 ms；改一条记录 1 片 178 ms。
2. **排队公平**（`aggregate.due_names`）：先筛到期、再按 `State.last_attempt` 升序（没试过的排最前）。
   退避到期的人只回到队尾，不再凭名字字典序占住队首，饿死问题消失。
3. **站点并发 + 整轮预算**（`aggregate.sync_l2(budget_seconds=...)`、`cli --budget-min`）：
   站点之间 `asyncio.gather` 并发、人之间仍串行（同一个人多站并发会重复合并同一份记录）；
   超过 `deadline` 置 `stats["budget_exhausted"]` 并收尾（照常 `pack()` + `state.save()`）。
   workflow 给 32 分钟，job 上限 45 分钟，留出 checkout / 校验 / 提交的时间。
4. **状态键改成数据 `key` + 瘦身 + 清孤儿**（`aggregate.State`、`tools/migrate_state_keys.py`）：
   键一律用数据 `key`（改名不变），只留被读的 `last_attempt` / `fail_streak` / `next_due`；
   去掉 `fields_hash` / `last_ok` 后 `state/actors.json` 从 3.15 MB 降到 2.18 MB；每轮收尾
   `State.prune()` 删「数据里没有、种子名单里也没有」的键，条数进 `state_pruned`。

**一个没解决的发现**：迁移前 15,457 条状态里有 219 条对不上记录，全是种子名单里从未入库的名字。
根因是 `key_of()` 不做繁简/异体归一 —— `priority.txt` 写繁體「三上悠亞」、数据里是日文新字体
「三上悠亜」，两边永远不是同一个 `key`。修它等于给所有记录换主键、重排 48 片，本轮不做，
已写进 README §7.1 当已知限制。

## 2027-01-02 跨源冲突留痕 / updated_at 语义 / 文档门禁（schema 1 → 2）

**问题一：来源打架没人知道。** `merge()` 按优先级取舍，输掉的那个值直接消失。数据看起来"干净"，
但两个源对同一个人身高给 160 和 167 时，我们既没法回头核对，也没法判断哪个源在乱写。

**问题二：`updated_at` 不可信。** 每轮 `merge()` 无条件刷新时间戳，一轮什么都没抓到也照样往前跳，
于是"这条记录多久没更新"这个最常用的判据失效。

**问题三：CI 里文档校验只是 warning。** `sync_readme_stats --check` 在 workflow 里只打 `::warning::`，
锚点漂了、数字过期了，Actions 照样绿。

**改动**：

- `scraper/models.py`：新增 `conflicts`（字段 → 最多 3 条 `{"source", "value"}`）。规则是「不同来源
  + 值不同」才记，同一个源自己改值不算冲突；条目一旦与当前值相同就清掉（`_clean_conflicts`），
  没有冲突就不写这个字段。
- `scraper/models.py`：`updated_at` 改为只在内容真的变化时前进 —— `_signature()` 去掉
  `updated_at` / `field_sources` 后比对；值没变、只是换了更权威的来源给同一个值，不算内容变化。
  这条对下游最有用：读 `updated_at` 就能判断"这轮到底有没有新东西"。
- `tools/actors_store.py`：`SCHEMA` 1 → 2（2 = 记录新增可选 `conflicts`）。分片字节没变，
  重写清单即完成升级；旧客户端不认识 `conflicts` 直接忽略即可，读到 1 也照常解析。
- `tools/validate.py`：`conflicts` 的结构校验 —— 字段名必须在可冲突出段集里、每字段 ≤ 3 条、
  条目只能有 `source`/`value`、来源在白名单内、值的类型与字段一致、不许存与当前值相同的陈旧条目。
- `actor-sync.yml`：末尾新增 **Docs stats gate**，`sync_readme_stats --check` 直接跑，非 0 让整轮失败。
  放在提交之后而不是之前 —— 数据已经 push，门禁只负责把漂移标红，不拿"丢一轮数据"换检查。

**没变的**：`field_sources` 依旧只记"当前值是谁给的"，冲突的历史靠 `conflicts` 补，两者不重叠。


## 2027-01-02 别名归一：图片序号不是别名

**问题**：`scraper/sources/gfriends.py` 把同名文件的**原始文件名变体**整包当别名
（`aliases = {variant for variant in variants}`），而 `base_name()` 本来就会把 `某甲-131.jpg`
收回 `某甲`。结果：全库 15,017 个别名里 1,512 条是纯图片序号（`base_name(别名) == key`），
涉及 328 条记录；最极端的 `吉高寧々` 挂了 988 个别名、单条记录 22,314 字节。这些噪声还会经
`hints_of()`（取 4 个）传给适配器当匹配线索 —— 别名少的记录等于拿 `某甲-12` 去撞别人的页面。

**改动**：

- `scraper/models.py` 的 `make_record()` 收别名时统一 `base_name(normalize_name(...))`，
  并丢掉等于 `name` / `key` 的项 —— 所有适配器一次修好，不只 gfriends。
- `scraper/sources/gfriends.py` 同步按基本名去重，显示名本来就是基本名。
- 新增 `tools/normalize_aliases.py` 清既有数据（`--dry-run` 可预演）：实测删 1,512 条、328 条记录，
  `with_alias` 从 9,996 降到 9,792（204 条记录只挂过序号，清完就没有别名了），
  全部 48 片重写，数据 23,766,909 → 23,736,450 字节。

**别名不设条数上限**：真别名越多越好，只清"归一后等于自己"的写法。

## 2027-01-02 把新指标摆到台面上 + 补测试

**问题**：`budget_exhausted`、`crashed`、`state_pruned`、`shards_written` 只躺在
`state/last_run.json` 里，workflow 既不 warning 也不进 step summary —— 预算用尽、某站适配器崩了、
一轮片都没写进去，Actions 页面上全是绿的，只能去翻日志才看得见。

**改动**：

- 新增 `tools/round_summary.py`：读上一轮 payload，输出 markdown 摘要；`--warnings` 只打
  `::warning::` 注解（预算用尽 / 适配器崩溃 / 全站故障 / 前 5 条错误）。空轮次（`shards_written=0`）
  不算异常，摘要里明写"数据未变，属于正常结果"，免得每 6 小时一条假警报。
- `actor-sync.yml` 在 Heartbeat 前加 `Round summary` 步骤，摘要进 `$GITHUB_STEP_SUMMARY`。
- 补测试：`State.prune()` 单测（有效集合外一律删）、预算用例里断言"用尽也走收尾、孤儿被清掉"、
  `round_summary` 的三条告警口径。

## 2027-01-02 清单补 `with_conflict`，示例值不再写死

- `index.stats` 增加 `with_conflict`（带 `conflicts` 字段的记录数）：不扫全量分片就能看出有多少条在跨源打架。
  README §5.2 总体情况表加一行，`tools/sync_readme_stats.py` 加对应锚点（老清单缺这个键时按 0 处理）。
- `data/Actors/README.md` 与 README 的 `index.json` 示例里 `shards_written` 从写死的 `3` 改成 `0`，
  并注明"它是每轮的量，真实值看当前 `index.json`"—— 示例值不该冒充常量。

## 2027-01-02 脏值过滤前移到写入端（`1901-00-00` 把整轮 CI 跑挂过）

**问题**：`07a412e` 那一轮 CI 在 `Validate` 步骤失败，日志原文是

```text
校验失败: 记录校验失败:
AKI: birthday=1901-00-00 不是合法日期
ANNA: birthday=0055-00-00 不是合法日期
```

站点偶尔会返回"只有年份、日月为 0"的生日（`1901-00-00`、`0055-00-00`），`tools/validate.py`
判非法 —— 而校验放在写盘之前，一条脏值就把整轮抓到的数据全判废，一轮白跑。结构（sha/分片/计数）
当时逐片核对是全对的，问题只在字段值本身。

**改动**：

- `scraper/models.py` 新增 `clean_field()`：`birthday` 必须是真实存在的日期（顺带把 `1990-5-6`
  补零成 `1990-05-06`）；`height`/`bust`/`waist`/`hip` 必须是区间内整数（`"160"`、`"160cm"`、`160.0`
  都认，超区间整条丢）；`cup` 归一成大写 A–K；`gender` 归一成小写枚举。认不出合法含义就丢字段，
  不猜、也不写进 `conflicts`（那是"两个来源给出不同有效值"才记的东西）。
- `make_record()` 在写入前逐个字段过 `clean_field`，并支持 `dropped` 列表收集被丢掉的值；
  `sync_l2` 汇总成 `stats.dropped_values` / `stats.dropped_samples`。
- 取值口径收拢到 `scraper/models.py`（`NUMBER_RANGES`、`GENDERS`、`CUP_RE`、`BIRTHDAY_RE`），
  `tools/validate.py` 从那里 import，不再各写一套 —— 否则两边一改就悄悄漂移。
- `tools/round_summary.py` 把"脏值过滤 N 处"写进摘要；超过 20 条打 `::warning::`（零星脏值是站点常态，
  成片出现说明某个适配器的解析格式变了）。空轮次仍不算异常。
- 测试：新增 `tests/test_field_rules.py`（生日/三围/罩杯/性别的取舍，以及"`make_record` 出来的记录
  一定能过 `validate_item`"这条同源断言）；`test_actors_store.py` 里拒绝非法值的三例改成直接把脏值塞进
  记录，验证校验端对旧数据/手改数据仍能兜住。

**为什么不在校验端放宽**：放宽等于把脏值放进公开数据，下游（MyAmane 等）照样会读到
`1901-00-00`。脏值在入口处丢掉，校验端保持严格，CI 才是真的门禁。

## 2027-01-02 站点健康去掉本地历史：`sites.json` 只留本轮参与抓取的站

**问题**：`state/sites.json` 里同时留着 CI 与本地跑出来的记录，读起来会得出相反结论：

```json
"minnano": { "fail_streak": 0, "last_error": "…状态 403", "last_ok": "2027-01-01T17:25:33Z" }
```

CI 里 `minnano` 一直是 403，而本机 `--sites minnano --kana-only` 跑成功那次把 `last_ok` 盖上去、
还把 `fail_streak` 清零了 —— 于是"CI 能不能用 minnano"这个关键事实在状态文件里完全看不出来。
`javdb` / `javbus` / `javdatabase` 三个条目同理，全是本地探针留下的，CI 根本不跑。

**改动**：

- `State.keep_sites(active)`：删掉不在本轮 `--sites` 里的站点条目，返回删了几条；`sync_l2` 收尾
  在 `prune()` 之后调用，条数记进 `stats.stale_sites`，摘要里提一句（常规动作，不告警）。
- 清掉现有 `sites.json` 里的 4 条本地历史，只留 `wikipedia` / `wikidata`。
- README §7.1 改口径：`sites.json` 是**运行时熔断状态**，不是站点审计历史；"某站能不能用"属于
  验证结论，写在 §6.4。
- 测试：`keep_sites` 单测（本轮熔断状态不能被误清）+ 一条 `sync_l2` 级断言（本地历史会被收敛掉）。

**为什么不是"按运行环境打标"**：`fail_streak` / `skip_until` 是短期运行时状态，留着不在用的站点
没有意义 —— 熔断只对"还在跑的站"有意义。要留历史就该另开审计文件，而不是往熔断状态里塞。

## 2027-01-02 换源实测：`minnano` 的三围能力在 CI 拿不到，候选源逐个排除

**背景**：三围/罩杯只有 `minnano` 抽得到，而它在 CI 里始终 403 —— 数据侧的结构性卡点。
核对后只有两条路：给 minnano 找 CI 通道，或换一个能在 CI 里跑的源。选了换源，先把候选排除到只剩一个。

**实测（本地家宽 + 云主机两条出口）**：

| 候选 | 结果 |
| --- | --- |
| `avdbs` | 可达，但是韩文站且**要登录**：搜索要 `iux_kwd_srch_log2.php` 取 `seq` 再 `menu/search.php`，API 直接返回反爬脚本（`localStorage['ncc']` 三次刷新）或"회원가입…로그인을 하셔야 합니다."。排除 |
| `av-wiki` | 可达，`wp-json` 也能搜到条目，但命中全是单部作品页（`/ssis-834/`），页内既无 `スリーサイズ` 也无 `バスト`，`extract_profile` 返回 None。印证 README「作品站」的旧结论，排除 |
| `javdatabase` | 本机 `All connection attempts failed`；但它已有适配器、能抽生日/身高/三围，只是 slug 是罗马字、按中文名 0 命中。**唯一还能救的候选** |

**两个不能用的探针环境**（重要，避免再白跑）：

- 本机家宽到 `javdatabase` / `javbus` / `avbase` / `jav321` 全部连接失败。
- 云主机（阿里云北京，出口是白名单 envoy 代理）到这些站一律 `503 server: envoy`，`dmm` 是地域封锁页，`minnano` 也 503。
- 结论：**两者都不能代表 GitHub Actions 的出口**，一个源"能不能用"只能在 CI 里跑探针定论。

**改动**：

- `scraper/probe.py`：新增 `SAMPLE_ROMAN = "Yua Mikami"` 与 `Candidate.roman` 标记，对罗马字 slug 的站
  多跑一遍 `search-roman` —— 否则"按中文名查不到"会被误读成"这站没用"。同时把 `minnano` 加进
  `CANDIDATES`（用普通 HTTP 打，就是要记录 CI 侧的真实状态码，而不是靠印象）。
- `.github/workflows/actor-sync.yml`：`workflow_dispatch` 新增 `probe_sites` 输入 → `env.PROBE_SITES`；
  以前它写死在 workflow 顶层 `env`，dispatch 覆盖不了，验一个源就得改文件再推一次。探针轮次下
  校验/刷文档/心跳/提交/文档门禁全部 `if: env.PROBE_SITES == ''` 跳过，不会把 `state/last_run.json`
  的变化当成"自动同步演员数据"提交上去。
- README §6.4 补两行实测结论 + 一条"探针结果只在跑探针的出口上成立"的规矩；§7 更新触发参数。

**2027-01-02 探针首跑（`probe_sites=javdatabase`，run 53275542757，绿）暴露了探针自己的两个毛病**：

| 阶段 | 结果 |
| --- | --- |
| `home` | 通，134,742 B，0.6 秒，`looks_blocked: false`（不是 Cloudflare 验证页） |
| `wp-json` | 401 —— 该站搜索接口要鉴权，不能用作抓取通道 |
| `search`（三上悠亜）/ `search-roman`（Yua Mikami） | 都通，各返回 20 / 25 个 `/idols/` 链接 |
| 详情抽取 | `fields: {}` —— `detail_url` 是 `/idols/?_sort_=most_favorited` |

即：站在 CI 里**可达**，罗马字搜索**有结果**，但探针只打开第一个 `/idols/` 链接，而第一个是"按收藏排序"的索引页。
差点据此得出"这站抽不到三围"的错误结论。修法（已落地）：

- 取链正则收紧成 `/idols/<slug>/`（`[^"?#/]+`），排序/筛选参数页不再被当成演员页；
- 详情阶段按顺序最多试 `DETAIL_TRIES = 5` 个链接，记 `detail_index` / `detail_attempts`，有一页能抽出字段就停；
- 新增 `links_with_labels()`：把结果链接的**文字**一起抽出来（`labels` / `label_has_sample`）。
  这一步是必须的 —— 本站 slug 是罗马字、中文名对不上，判断命中只能看链接文字；
  而"页面上出现过这个词"（`name_present`）连搜索框回显都算，不能当命中。
- 词序问题浮上水面：站上常见写法是 `Mikami Yua`，而 gfriends 文件名多是姓在前 `Abe Kanna`。
  `name_matches()` 用的是"互相包含"，**词序反过来就匹配不上** —— 罗马字桶的真实命中率
  要看 `label_has_sample` 与第 3 步的 `sites_detail.javdatabase.record` 才能定。
- 测试：`tests/test_probe_links.py`（排序入口被排除、链接文字剥标签、重复链接合并、同 URL 保留带文字的那条）。

**2027-01-02 探针二跑（`probe_sites=javdatabase`，run 53276464975，绿）—— 罗马字桶验通**：

| 项 | 结果 |
| --- | --- |
| `home` | 通，0.2 秒，`looks_blocked: false` |
| `wp-json` | 401，不可用作通道 |
| `search`（三上悠亜） | 通、59,846 B，但 `detail_links: 0` —— **中文名在这站查不到** |
| `search-roman`（Yua Mikami） | 通、84,819 B，`detail_links: 2`，`label_has_sample: true` |
| 链接文字 | `Yua Mikami`（与 gfriends 的罗马字写法词序一致，不是 `Mikami Yua`） |
| 详情抽取 | `detail_index: 1`，193,923 B → `height 159 / bust 85 / waist 57 / hip 88 / cup G` |

结论：站点在 CI 里可用，罗马字搜索能命中，三围/罩杯抽得到；中文名确实不行。
不过"词序一致"这条结论是假的（见下一条实测）。

**2027-01-02 罗马字桶真实批次（`sites=javdatabase script=roman limit=30 skip_l1`，run 53277760089）**：

| 指标 | 值 |
| --- | --- |
| `sites_detail.javdatabase` | `record 1 / none 29 / error 0 / breaker 0` |
| 命中 | 只有 `Ami`（单词名，不涉词序）→ `156 / 83-56-85 / C`，`provider_id: ami` |
| 落空的 29 个 | 清一色双 token、姓在前：`Akane Haruna`、`Akimoto Mai`、`Akase Shoko`、`Akina IMAI`… |

诊断：站上链接文字是"名 姓"，数据是"姓 名"，`name_matches()` 的"互相包含"两边都不成立
→ 页面其实搜得到，但被判成查无此人。单 token 名（`Ami`）不受影响，所以恰好中一个。

修法（同日落地）：`name_matches(..., latin_order_free=True)`，只有 `javdatabase._pick` 打开。
两侧都是 2–4 个纯拉丁 token 时按 token 集合相等判命中，折重音、忽略大小写；
汉字/假名路径不动（`三上悠亜` 与 `悠亜三上` 仍不算同一人）。测试 `tests/test_name_matches.py` 8 例。

**同批 30 个复查（run 53278388277）：命中 1 → 7（3.3% → 23.3%）**，`record 7 / none 23 / error 0`，
`with_profile` 10,490 → 10,497，`filled 0`（这批是补字段、不是新档案）。
说明词序确实是主因，剩下的 `none` 是站上真的没有这些人。

**但这一轮的数据没上去**——`Commit if changed` 步骤连续 3 次被拒后放弃（`0c60386` 没 push 成功），
7 条命中只存在于那次 runner 里，已丢。原因：这一批和同时触发的 push 批撞在一起（`concurrency` 组是
`actor-sync`、`cancel-in-progress: false`，按规则应排队，实际重叠了），两边都改了 `README.md`
的派生统计，`git rebase` 冲突 → `--abort` → 重试三次 → `exit 1`。
修法（同日）：被拒时不再 rebase，改成 `git fetch` + `git reset --soft origin/main` + `sync_readme_stats`
重算 + 重新 `add/commit`，把本轮结果整体盖到最新 main 上——单行 JSON 分片不存在可合并的语义，
rebase 只会把整轮丢掉。

**同批补跑（run 53279335302）：`record 10 / none 20`（33.3%），数据已落地**

- 提交 `9771f2c`（`chore(data)`），`with_profile` 10,497 → 10,508，分片 24,203,936 字节；
- `Commit if changed` 与 `Docs stats gate` 两步都是 success，新修法没有引入回归；
- 两批合起来看：词序修好前 1/30（3.3%），修好后 7/30、10/30（23%、33%）。
  剩下落空的是站上确实没有的人，不是匹配问题。

**2027-01-02 罗马字桶改为单独排期（用户拍板"单独跑"）**：workflow 加第二条 cron `40 3 * * *`
（UTC 03:40 = 北京 11:40，每天一次），该轮固定 `--limit 200 --sites javdatabase --script roman --skip-l1`，
用 `github.event.schedule` 区分是哪条 cron；主轮 `10 */6 * * *` 不变。选择"同文件两条 cron"
而不是新建 workflow：提交/校验/刷文档/文档门禁四段逻辑不必复制一份，`concurrency` 也就天生串行。
按每天 200 个算，3,004 条约 15 天扫完，之后按查空冷却阶梯复访。

**2027-01-02 手动跑一轮 200 个验证排期（run 53281359962，全绿）**：

| 指标 | 值 |
| --- | --- |
| `names` | 200 |
| `sites_detail.javdatabase` | `record 74 / none 126 / error 0 / breaker 0`（**37%**） |
| `Sync` 用时 | 581.6 秒（约 9.7 分钟），`--budget-min 32` 余量充足 |
| 数据 | `with_profile` 10,508 → 10,586，分片 24,222,932 字节，提交 `d3056b5` |
| 其余步骤 | Validate / Sync docs stats / Commit / Docs stats gate 全 success |

池子现状（本地算）：罗马字桶 3,004 条里 **469 条已进冷却**（近期查空），**2,535 条待查**；
按每天 200 个算约 **13 天**扫完。命中率 37% 高于 30 个批次的 23%–33%，
说明小批次样本偏倒霉（队列按上次尝试时间排序，先跑的是最生的名字）。

**2027-01-02 轮次参数从 workflow 表达式搬进 `tools/round_env.py`**：
`schedule` 事件没法手动触发，`github.event.inputs.sites || (github.event.schedule == '40 3 * * *' && ...)`
这种表达式写错了只有等第二天那一轮跑出来才知道。现在事件+输入在 Python 里算成
`LIMIT/SITES/SCRIPT/SKIP_L1/ROUND_LABEL` 写进 `GITHUB_ENV`，`tests/test_round_env.py`
把五种入口（主轮 cron / 罗马字轮 cron / push / 带参手动 / 空参手动）和"cron 值两边写一份"
全部钉住（8 例）。新加 cron 忘了登记时会跑到主轮、但 `ROUND_LABEL` 会写
`未知触发(schedule=...)`，日志里一眼能看出来。

## 2027-01-02 `image_urls` 主地址改 raw GitHub（原 jsDelivr）

**决定**：头像地址一律写 `raw.githubusercontent.com/gfriends/gfriends/master/Content/...`，
不再是 jsDelivr。README §11 里"要不要改成 raw 主"那条待定项随之关闭。

**为什么**：jsDelivr 对 gfriends 的图片不是统一出图 —— 部分文件直出 200、部分 301 到 raw，
而且 HEAD 与 GET 结果还不一致（2027-01-02 实测，见上一条"图片域名纠错"）。"jsDelivr 为主"在图片上
本来就不成立，写 raw 是把真实的最终地址写进数据，客户端不必再靠跟随跳转。

**改动**：

- `scraper/sources/gfriends.py`：`_image_urls` 返回 raw 地址；删掉 `CONTENT_CDN` 常量，改为在注释里写明
  jsDelivr 等价地址（host 换回 `cdn.jsdelivr.net/gh/gfriends/gfriends@master/Content` 即可，路径一致）。
- `tools/migrate_image_host.py`：一次性迁移工具，只换域名前缀、路径不动，幂等（已是 raw 的跳过），
  迁完走 `pack()` 重算 `bytes`/`sha256`/`stats` 与 `updated_at`。
- 数据：32,702 条里 32,555 条有头像，全部迁完（69,974 个 URL）；分片总字节 23,770,303 → 24,190,147
  （raw 地址比 jsDelivr 长约 6 字节/条）。`with_avatar` 仍是 32,555。
- `tests/test_gfriends_images.py`：钉住"`image_urls` 必须是 raw、不含 jsdelivr、不带 `?t=` 缓存时间戳"，
  以及 `source_urls` 存的是仓库页面而不是图片直链。
- README §5.2 / §6.2 / §3.1 / §11 四处口径同步。

**没动的**：`Filetree.json` 的**取用**顺序仍是 jsDelivr 优先、raw 兜底（国内拉 6.5 MB 索引 jsDelivr 更稳），
与"记录里写什么地址"是两件事。`tools/verify_published.py` 的 `--cdn` 参考项也不变。

## 2027-01-02 工作池分语种桶 + 噪声出池 + 查空冷却阶梯

**问题一：查空没有记忆。** `State.record_miss()` 只把 `next_due` 推到 +7 天、`fail_streak` 清零，
于是扩面池里 4 千多个"上一轮已经确认查不到"的假名名，每 7 天被无条件重扫一遍，永远零收益。

**问题二：噪声名照常排队。** gfriends 的 `Filetree` 文件名里有 `あき21歳`、`屑男BOX3`、`♡みるく♡`、
`Misaki19` 这类写法，加上 AllMovies 的多人合串 `A(B、C)`，共 555 条。它们在任何站点都查不到，
却和正常名字一样吃 `--limit` 的配额。

**问题三：`--kana-only` 筛错了方向。** 这个开关当初是为了"只喂日文站能命中的写法"，实际只保留了
含假名的名字，把**14,396 个汉字名挡在门外**；而 minnano 按汉字名是能查到的 ——
2027-01-02 随机抽 12 个纯汉字名（`折原純子`、`百枝萌`、`長瀬茜`…）直接按汉字查，**命中 6 个（50%）**，
命中即带回完整六项（生日/身高/三围/罩杯），例：`折原純子` 1962-04-19 / 152 / 82-56-81 / B 罩杯。

**改动**：

- `aggregate.name_script()` + `SCRIPT_BUCKETS`：按可检索写法分 `kana` / `kanji` / `roman` / `mix` / `other`，
  噪声单独标成 `noise`（出池标记，不是桶）。
- `aggregate.is_noise()`：用**字符白名单**判噪声 —— 除字母（任何语言）、组合符号、空格、中点、连字符
  之外出现任何字符就算。用白名单而不是罗列坏字符，因为 gfriends 的写法永远列不全。
  两处**不该**剔的坑：`あみちゃん`/`てんしちゃん` 这类带尊称的是真条目（上一轮 minnano 靠它们命中），
  `アテナ・ファリス` 这类带中点的外国人名音译也能查到。
- `aggregate.filter_pool()` + `work_pool(scripts=...)`：过滤发生在**取 `--limit` 名额之前**，
  否则名额会被用不上的桶占满（这正是早期 `--kana-only` 事后筛踩的坑）。
- `--kana-only` **删掉**（不留兼容），换成 `--script kana,kanji,roman,mix,other`；
  workflow 的 `workflow_dispatch` 输入 `kana_only` 同步换成 `script`。
- `State.record_miss()` + `MISS_LADDER = (30, 90, 180, 365)`：按查空次数拉长冷却，第 4 次起冷冻一年，
  次数与档位记在 `state/actors.json` 的 `miss_count` / `miss_days`。成功抓取只清 `fail_streak`，
  **保留** `miss_count`，下次再查空接着往上跳档。
- payload / dry-run 现在带 `pool_scripts`、`pool_sizes`（各桶条数）、`pool_usable`，看得到池子长什么样。
- 测试：`tests/test_work_pool_buckets.py`（分桶、噪声边界、按桶过滤、冷却阶梯与成功不清计数）；
  顺手删掉只被旧 `--kana-only` 用的 `has_kana_any`。

**当前池子（2027-01-02，扩面 22,227 + 复核 10,475）**：`kana` 14,740 / `kanji` 14,396 / `roman` 3,004 /
`mix` 6 / `other` 1 / `noise` 555，可用 32,147。`kanji` 与 `roman` 的**中文译名**极少 ——
纯汉字名绝大多数是 gfriends 头像名（日文写法），这也是"汉字名能查"的原因。
