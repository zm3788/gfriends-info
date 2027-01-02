# gfriends-info

独立的演员资料数据服务：自动抓取、聚合、发布演员资料 JSON，二期补演员写真元数据，三期再加只读查询接口。

- 状态：一期已上线并完成首轮覆盖率冲刺。**当前数据规模与逐字段填充率统一看 §5.2**（本文只留这一处口径，不重复列举）。`wikipedia`、`wikidata` 的 Actions 定时任务已恢复，**每 6 小时自动跑一轮**并自动补心跳（见 §7）
- 待办：见 [TODO.md](TODO.md)（一期静态数据 / 二期演员写真元数据 / 三期只读 API）
- 建立日期：2027-01-01
- 仓库：`zm3788/gfriends-info`（公开，`main` 分支）
- 服务对象：任何需要演员资料的客户端，不绑定某个应用

> 这是一个独立项目。它只负责“生产演员数据 + 提供数据服务”，不包含任何客户端代码、客户端配置或客户端同步逻辑。

## 1. 定位

`gfriends-info` 做三件事：

1. **自动抓取**：从 gfriends、Minnano、JavDB、Wikipedia 等来源抓演员资料。
2. **聚合发布**：把多来源结果合并成统一 JSON，按分片存进 Git。
3. **提供数据服务**：通过 Git raw / CDN 提供静态数据，后续加只读 HTTP API。

它不是：

- 不是某个媒体库的插件。
- 不是影片刮削器。
- 不存视频、不存图片二进制。
- 不保存站点登录态、cookie 或 `raw` 页面快照。

## 2. 目标

### 2.1 核心目标

- 建立一份可版本化、可校验、可增量更新的演员资料数据集。
- 自动更新 gfriends 提供的头像与别名索引。
- 对重点演员自动补全生日、身高、三围、出生地、简介等档案字段。
- 提供稳定的数据格式和查询接口，让任何客户端都能消费。
- 数据更新不依赖某个客户端在线。

### 2.2 非目标

- 不追求第一版就抓完 gfriends 的全部演员档案。
- 不提供写接口，不允许外部修改数据。
- 不做用户系统、收藏、评分等业务数据。
- 不做图片存储和图片处理，只记录头像 URL。
- 不替客户端做缓存、合并、字段锁定等业务逻辑。

## 3. 数据服务形态

分两层：

### 3.1 静态数据服务

Git 仓库本身就是数据源（公开仓，2027-01-01 起可直连）：

```text
https://raw.githubusercontent.com/zm3788/gfriends-info/main/data/Actors/index.json
https://raw.githubusercontent.com/zm3788/gfriends-info/main/data/Actors/shard-XX.json
```

分片地址把 `index.json` 换成 `shard-XX.json` 即可，无需 token。

**不要用 jsDelivr 的 `@main`**：它按文件缓存分支内容，机器人一提交就出现 `index.json` 是新版、分片还是旧版，`sha256` 校验必然失败（2027-01-01 实测 jsDelivr 停在首版 `with_profile=0`，raw 已是 68）。一定要用它，就把地址钉到某个 commit sha。同一条理由现在也适用于记录里的头像地址：`image_urls` 一律写 raw GitHub（§6.2）。

raw 也有几分钟边缘缓存，所以校验不通过时按"缓存过渡期"处理：等 5–10 秒重取，连续超过 10 分钟仍不符才算数据问题。

客户端流程：

1. 取 `index.json`，拿 `schema`、`shard_count`、`updated_at`、各片 `sha256`。
2. 按需下载分片。
3. 校验 `bytes`、`sha256`、`count`、`total`、`key` 唯一。
4. 本地缓存，用 ETag / `updated_at` 判断是否更新。

优点：零服务器成本、天然版本化、CDN 可缓存。
缺点：查询不方便，适合全量同步或按分片读取。

### 3.2 只读 HTTP API

第二阶段加一个轻量只读 API，建议 Cloudflare Worker：

```text
GET /v1/actors/{key}
GET /v1/actors?key=a&key=b          # 批量，最多 100
GET /v1/search?q=...&limit=20
GET /v1/avatars/{key}               # 302 到最佳头像 URL
GET /v1/health
```

API 只读 Git 数据，不直接抓站；数据更新仍由 GitHub Actions 完成。

- `Cache-Control: public, max-age=300, s-maxage=3600`
- 支持 CORS
- 按 IP 限流，默认 60 次/分钟
- 返回 ETag，客户端可条件请求
- 不需要登录；高流量可加可选 token

## 4. 目录结构

```text
gfriends-info/
├─ README.md                     # 本方案
├─ TODO.md                       # 三期待办
├─ data/
│  ├─ Actors/
│  │  ├─ index.json              # 清单，最后写
│  │  ├─ shard-00.json ... shard-47.json
│  │  └─ README.md               # 数据格式规范（给其他 agent / 客户端看）
│  ├─ seed/
│  │  ├─ priority.txt            # 建库初期的种子名单（3,391 个，已抓完，不再是工作池）
│  │  ├─ extra.txt               # 手动补充的演员名（--pool seed 时才生效）
│  │  └─ README.md               # 名单生成口径
│  └─ search/
│     └─ alias-00.json ...       # 别名/前缀索引（API 阶段，尚未生成）
├─ state/
│  ├─ actors.json                # 每个演员的抓取状态
│  ├─ sites.json                 # 站点熔断状态
│  ├─ last_run.json              # 每轮结果与站点健康度（诊断用）
│  └─ heartbeat.json             # 防 60 天无提交停用
├─ scraper/
│  ├─ sources/                   # 各站点适配器 + browser.py（浏览器指纹会话）+ generic.py（通用标签抽取器）
│  ├─ probe.py                   # 站点可达性探针（probe 子命令）
│  ├─ aggregate.py               # 多来源合并、工作池派生（扩面+复核）、到期判定、站点熔断
│  ├─ models.py                  # 数据模型与字段优先级
│  └─ cli.py                     # 抓取入口（l1 / l2 / sync / check / stats / probe）
├─ docs/
│  ├─ data-service-log.md        # 数据服务日志（落地事实、实测结论、踩过的坑）
│  └─ phase2-photobooks.md       # 二期写真元数据方案
├─ tools/
│  ├─ actors_store.py            # bucket / pack / unpack / check
│  ├─ validate.py                # 结构和字段校验
│  ├─ sync_readme_stats.py       # 把文档里的规模数字刷成当前数据（数据更新后自动跑）
│  ├─ seed_from_allmovies.py     # 从 AllMovies 生成 priority.txt
│  ├─ verify_published.py        # 按客户端方式走 HTTP 复核线上数据
│  └─ heartbeat.py               # 闲置 30 天才写心跳
├─ worker/
│  └─ src/                       # Cloudflare Worker（API 阶段）
├─ tests/                        # 7 个文件、38 个用例
└─ .github/
   └─ workflows/
      └─ actor-sync.yml
```

## 5. 数据模型

### 5.1 分片规范

照 `fnv1a32-mod`：

- 默认 `shard_count = 48`
- `bucket = FNV-1a32(key) % shard_count`
- 每片只有 `{"items":[...]}`
- 每片 `items` 按 `key` 排序，减少 Git diff
- **只写内容变了的片**：`pack()` 逐片算好字节后与磁盘上的旧文件逐字节比较，相同就跳过（`index.json` 的 `shards_written` 记本轮真正落盘几片）。一轮只补几十个人时，48 片里通常只有几片变，其余不再重写 20 多 MB
- 写入顺序：分片 → 状态 → 最后 `index.json`
- `index.json` 是数据更新的提交点；**没有片变化的一轮不刷新它的 `updated_at`**，所以它表示“这份数据上次真的变了是什么时候”，读到时间不变就是没新数据
- 分片数变更会重排所有 key；客户端不要写死 48，按 `index.json` 的 `shard_count` 计算

`index.json`：

```json
{
  "schema": 2,
  "algorithm": "fnv1a32-mod",
  "shard_count": 48,
  "updated_at": "2027-01-01T00:00:00Z",
  "total": 0,
  "count": 0,
  "stats": {
    "with_profile": 0,
    "with_avatar": 0,
    "with_alias": 0
  },
  "shards_written": 0,
  "shards": [
    {
      "name": "shard-00.json",
      "count": 0,
      "bytes": 0,
      "sha256": "..."
    }
  ]
}
```

约束：

- 每片校验 `bytes`、`sha256`、`count`。
- 全量校验 `total == count == 所有片 count 之和`。
- 全量校验 `key` 唯一。
- 任一片不合格，整轮不提交。
- `schema` 只在记录结构或算法不兼容时升；`shard_count` 可变，客户端按 `index.json` 读取。
- 当前是 **`schema 2`**：相对 1 只多了一个**可选**字段 `conflicts`（§5.2），字段集本身没变 —— 读到 2 但不认识 `conflicts` 就忽略它，读到 1 的旧仓按老规则照常解析。

### 5.2 字段定义与当前状态

本节是**数据当前状态的唯一口径**，其它小节只引用、不另列数字。表里的条数与填充率由 `tools/sync_readme_stats.py` 在每轮数据更新后自动重算（按行锚点改写，手改数字会被覆盖）。

**总体情况**：

| 项 | 当前值 |
|---|---|
| 记录数 | 32,702 |
| 分片 | 48 片 |
| `stats.with_profile` | 10,601（32.4%） |
| `stats.with_avatar` | 32,555 |
| `stats.with_alias` | 9,855 |
| `stats.with_conflict` | 4 |
| `updated_at` | `2027-01-02T11:43:21Z` |

`with_profile` = 至少填了一个档案字段（生日 / 身高三围 / 出生地 / 简介）的记录数；`with_avatar` = 有 `image_urls`；`with_alias` = 有别名。剩下的 22,101 条只有身份与头像，就是扩面池（§6.3）。`with_conflict` = 带 `conflicts` 字段（跨源数值打架）的记录数，不看这个就得扫全量分片才知道有多少条在冲突。体积、单片大小与下载量见 §5.4。

**逐字段**（`条数` = 该字段非空的记录数，`填充率` = 条数 ÷ 记录数）：

| 字段 | 类型 | 说明 | 条数 | 填充率 |
|---|---|---|---|---|
| `key` | string | 稳定键，分片用；生成后不再改 | 32,702 | 100.0% |
| `name` | string | 当前展示名，允许后续修正 | 32,702 | 100.0% |
| `aliases` | string[] | 别名，不含 `name` | 9,855 | 30.1% |
| `gender` | string | `female` / `male` / `unknown`，缺省不写 | 0 | 0.0% |
| `birthday` | string | `YYYY-MM-DD` | 8,297 | 25.4% |
| `birthplace` | string | 出生地 | 4,129 | 12.6% |
| `height` | number | cm | 8,312 | 25.4% |
| `bust` | number | cm | 8,671 | 26.5% |
| `waist` | number | cm | 8,655 | 26.5% |
| `hip` | number | cm | 8,657 | 26.5% |
| `cup` | string | A–K | 10,299 | 31.5% |
| `overview` | string | 简介 | 257 | 0.8% |
| `tagline` | string | 短句 | 0 | 0.0% |
| `image_urls` | string[] | 头像 URL，不存图片文件 | 32,555 | 99.6% |
| `provider_ids` | object | 站点 → 站点内 ID | 32,702 | 100.0% |
| `source_urls` | object | 站点 → 页面地址 | 32,702 | 100.0% |
| `field_sources` | object | 字段 → 实际来源站点 | 32,702 | 100.0% |
| `updated_at` | string | UTC ISO | 32,702 | 100.0% |

两点说明：`gender`、`tagline` 目前**全库无值**（抓取端还没写这两个字段），列在表里是让格式定义完整，不是已填充；`cup` 的填充率比三围高 —— 有相当一部分记录只给了罩杯、没给 `bust`/`waist`/`hip` 的具体数字。

规则：

- 空字段省略，不写 `null`。
- `key` 是身份，`name` 是展示名；改名时保留 `key`，旧名并入 `aliases`。
- `aliases` 永远取并集，不因某次抓取失败而删除；条数不设上限，但**别名先归一到基本名**，图片序号写法（`某甲-131`）不算别名 —— gfriends 的同名文件会带序号，早先整包塞进别名，`吉高寧々` 一条挂了 988 个（2027-01-02 已清，见 §6.5 与 `tools/normalize_aliases.py`）。
- 不发布 `raw` 站点快照。
- 头像只存 URL；一律写 **raw GitHub** 地址（`raw.githubusercontent.com/gfriends/gfriends/master/Content/...`），不写 jsDelivr（2027-01-02 改，见 §5.4 与 `docs/data-service-log.md`）。
- `provider_ids` 用于同名演员消歧。
- **`conflicts`（可选，`schema 2` 起）**：不同来源对同一字段给出不同值时留痕，形如 `{"height": [{"source": "wikipedia", "value": 160}]}` —— 正式字段里是优先级更高那家的值，这里存输家的值，每字段最多 3 条；同一个源自己改了值不算冲突。没有冲突就不写这个字段。
- **`updated_at` 只在内容真的变了才刷新**：一轮什么都没抓到不会让时间戳往前跳，所以"多久没更新"是可信的；只换了更权威的来源给同一个值也不算内容变化（那是 `field_sources` 的事）。
- **入库前先清洗字段值**（`scraper/models.py` 的 `clean_field`）：`birthday` 必须是真实存在的日期，`height`/`bust`/`waist`/`hip` 必须是区间内的整数，`cup` 必须是 A–K，`gender` 必须是枚举值；认不出合法含义的值整条丢掉，不猜也不写进 `conflicts`。尺度以"能确定含义"为界：`1990-5-6` 补零、`160cm` 认成 `160` 都收，`1901-00-00`（日月为 0）这种直接丢。取值区间与校验端 `tools/validate.py` 同源，脏值进不了数据，CI 的 `Validate` 只做兜底。被丢掉的数量记在 `state/last_run.json` 的 `l2.dropped_values`（不进 `index.stats`，它不是全库属性），一轮超过 20 条会在摘要里告警（说明某个适配器的解析格式变了）。

### 5.3 字段来源优先级

实际顺序就是 `scraper/models.py` 里的三个元组，改代码即改优先级：

| 字段 | 优先来源（左高右低） |
|---|---|
| 生日、身高、三围、罩杯、出生地（`PROFILE_FIELDS`） | `minnano > javdb > javdatabase > avbase > javbus > wikidata > wikipedia > theporndb` |
| 简介、短句（`OVERVIEW_FIELDS`） | `wikipedia > theporndb > javdb > avbase > wikidata > javdatabase` |
| 头像（`image_urls`） | `gfriends > javdb > theporndb > avbase > javbus > wikidata` |
| 别名 | 所有来源取并集，不看优先级 |

规则：已有字段来自更高优先级来源时不覆盖；同优先级来源可以更新值；新来源优先级更高才替换。
被换掉的那个值不是丢掉就算了 —— 不同来源给出不同值时，输家写进 `conflicts`（§5.2），方便回头核对哪个源在乱写。

注意 `minnano` 名义上是档案第一优先，但它**只在本地跑**（§6.4），CI 里实际写档案的主力在历史上是 `wikipedia` 与 `wikidata`；本地跑过 minnano 的记录，之后 CI 的 wikipedia 数据不会把 minnano 已填的值改回去。按 `field_sources` 全量统计，档案类字段来自 `minnano` 的远多于其它站点 —— `with_profile` 那批记录**几乎全是 minnano 的功劳**，wikipedia 只补了简介与少量生日。

### 5.4 数据规模

现场实测（`data/Actors/` 当前版本；行内数字由 `tools/sync_readme_stats.py` 随数据更新自动重算）：

| 项 | 实测值 |
|---|---|
| 分片 | 48 片，每片 611–734 条 |
| raw 总计 | 24,232,825 B ≈ 23.1 MiB |
| 单片 raw | 443,600 – 545,203 B（约 433–532 KiB） |
| 48 片 gzip 合计 | 2,407,820 B ≈ 2.3 MiB |
| `index.json` | 6,382 B |

说明：

- 单片 0.42–0.52 MiB，已接近「每片 500 KiB 以内」的建议线；再往上补档案建议把片数从 48 提到 96。
- 每补一条档案，总量按约 400 B/条的量级增长（取决于简介长度）。不存图片二进制，仓库不会变成 10 GB；但每轮更新都会改写分片，Git 历史会慢慢增长，后续可按年做数据快照或迁移到 R2。
- 客户端能接受的下载量参考：拉全量 48 片 ≈ 22.7 MiB（gzip 后 ≈ 2.3 MiB）；只查一个人只需 `index.json` + 1 片 ≈ 0.45 MiB。

## 6. 数据来源与抓取策略

### 6.1 两层数据

| 层 | 内容 | 规模 | 更新方式 |
|---|---|---|---|
| L1 索引层 | 名字、别名、头像 URL、gfriends ID | 约 10.8 万头像条目归一后入库（条数与头像填充率见 §5.2） | 定时（每 6 小时）/ 手动 dispatch 时随 sync 刷新 Filetree |
| L2 档案层 | 生日、身高、三围、出生地、简介 | `with_profile`（至少填了一个档案字段）的条数与逐字段填充率见 §5.2 | 本地跑 minnano（主力）+ 定时/手动 dispatch 时抓 wikipedia/wikidata |

L1 是基础服务，成本低、覆盖广。
L2 是增值服务，按优先级逐步补，不追求一次抓完全部候选演员。

### 6.2 gfriends 索引

- gfriends `Filetree.json` 当前约 10.8 万个头像条目、总大小约 10.39 GB。
- 官方 `TotalNum` 徽章写 104,746，这是头像数量，不是演员人数。
- 只读 `Filetree.json`，不下载图片。
- 从路径和文件夹名提取演员名、别名、头像 URL。
- 同一演员多张图时，`image_urls` 保留多张，第一张为主头像。
- 头像 URL 一律写 raw GitHub：
  `https://raw.githubusercontent.com/gfriends/gfriends/master/Content/...`
  以前写 jsDelivr（`cdn.jsdelivr.net/gh/gfriends/gfriends@master/Content/...`），2027-01-02 换掉：jsDelivr 按文件缓存分支内容，同一批地址里有的直出、有的 301 回 raw（见 §5.4）。需要 CDN 的客户端自己把 host 换回去即可，路径完全一致。
- 这一步可以覆盖大量演员，但只有头像和别名，没有档案字段。

#### 6.2.1 规模口径

按 2027-01-01 的 `Filetree.json` 实测（`scraper/sources/gfriends.py` 的解析口径）：

| 口径 | 数量 |
|---|---|
| 头像条目 / 叶子文件 | 107,768 |
| 唯一目标头像名 | 34,445 |
| 名字过短被跳过（`MIN_NAME_LEN=2`） | 68 |
| 按“基本名”归并后入库 | 32,555 |

因此“10 万多个演员”不准确：10 万多是头像条目。按头像目标归并后入库约 3.26 万条；这个数字仍可能因同名不同人、别名未归并而有偏差。早期估算写作 39,399 个唯一名 / 28,926 个候选，已被上表实测口径取代。

数据会随 Gfriends Bot 更新变化，以上只是当前快照。

数据源：`https://github.com/gfriends/gfriends/blob/master/Filetree.json`。

### 6.3 工作池：从数据派生，种子名单只用于冷启动

**`priority.txt` 的定位是一次性种子，不是常驻工作池。** 它的作用只是把基础库快速铺开：从 AllMovies 12 个分片的演员字段生成 3,391 个名字，先抓这一批，让发布数据在几小时内从 0 变成几万条、其中有档案的从 0 变到一千多。

它已经完成了这个任务（3,391 个名字里 2,012 个含假名，全部抓过一遍）。**不再拿它当抓取队列**，原因是它只有 3,391 个名字、而数据里有 3 万多条记录，名单之外的人永远轮不到；同时它的 `due=0` 会让循环空转。

当前工作池由 `scraper.aggregate.work_pool()` 从**已发布数据自身**派生，分两个池：

| 池 | 口径 | 用途 | 当前规模（2027-01-02） |
| --- | --- | --- | --- |
| 扩面池 `expand` | 数据里任一档案字段都为空的 key | 补覆盖率，池子随补齐而缩小 | 22,101 |
| 复核池 `refresh` | 已有档案的 key | 定期回看源站字段变化，`next_due` 30 天 | 10,601 |

排池规则：扩面池在前、复核池在后；扩面池内部按「单人名 → `A(B、C)` 多人合串」分组，同组按 key 字典序，保证同一份数据顺序稳定、批次可断点续跑，并让命中率高的一批先跑。

**按语种桶分桶（2027-01-02）**：不同站点能认的写法完全不同，所以池子先按 `aggregate.name_script()` 分桶，用 `--script kana,kanji,...` 只跑需要的桶（过滤在取 `--limit` 名额**之前**）：

| 桶 | 判据 | 谁能查 | 池内条数（扩面+复核） |
| --- | --- | --- | --- |
| `kana` | 含假名（`あおい小春`、`アテナ・ファリス`） | minnano，命中率最高 | 14,740 |
| `kanji` | 纯汉字（`一之瀬瞳`，日文写法，**不是**中文译名） | minnano 按汉字名也能查（2027-01-02 实测 12 抽 6 中，命中即带回生日+身高三围罩杯） | 14,396 |
| `roman` | 纯拉丁（`Abe Kanna`） | javdatabase 这类罗马字 slug 的站 | 3,004 |
| `mix` | 汉字+拉丁混排（`Miku 未来`） | 哪站都不好使，只为复核池不丢人 | 6 |
| `other` | 其它文字 | 暂无 | 1 |
| `noise`（出池，不是桶） | 数字/标点/装饰符（`あき21歳`、`Misaki19`、`♡みるく♡`）或多人合串 `A(B、C)` | 任何站都查不到，**永不进池** | 555 |

判噪声用**字符白名单**：除了字母（任何语言）、组合符号、空格、中点、连字符，出现其它字符就算噪声。反过来要注意两件不该剔的事：`あみちゃん`、`てんしちゃん` 这类带尊称的是真条目（上一轮 minnano 就是靠它们命中入库的），`アテナ・ファリス` 这类带中点的外国人名音译也能查到。

- 数据完全为空（冷启动）时自动退回种子名单；
- 需要复刻早期行为时用 `--pool seed` 显式指定老名单；
- 名单的生成口径、清洗规则见 `data/seed/README.md`，生成脚本 `tools/seed_from_allmovies.py`，元数据 `data/seed/meta.json`。

实测口径（2027-01-01）：扩面池随机抽 30 个干净假名名字，minnano 命中 17 个（57%），单条约 1.8 秒；多人合串（337 个）基本必然查无此人，所以排在最后。

**2027-01-02 首轮扩面结果**：本地按每批 100 个假名跑完 136 批（13,317 个名字，回滚 0 批），假名部分的工作池被判定为空、循环自行退出。实际命中率 **66.4%**（8,838 个新增档案 / 13,317），远高于抽样估计的 57%；单批耗时 190–255 秒。`with_profile` 的变化见 §5.2。

现在的扩面池剩下的 key 主要是**汉字名（14,396）与罗马字名（3,004）**，以及上一轮已查空的假名名（约 4.4 千，见下方冷却规则）。汉字名不是没救：minnano 按汉字名能查到（2027-01-02 实测 12 抽 6 中），只是当初用 `--kana-only` 把它们挡在门外；罗马字名要看 javdatabase（§6.4），中文译名则确实查不到（见 §10）。

**查空要留记忆**：站点明确回答"没这个人"时不算失败、不动 `fail_streak`，但按查空次数拉长冷却 —— 第 1 次 30 天、第 2 次 90 天、第 3 次 180 天、第 4 次及以后 365 天（等于冷冻，不再吃配额），各次数记在 `state/actors.json` 的 `miss_count` / `miss_days`。早期是固定 7 天，同一批查不到的名字每 7 天被无条件重扫一遍，纯粹白烧预算。


排队顺序：`aggregate.due_names()` 先筛到期、再按**上次尝试时间升序**排队 —— 从没试过的排最前，其次是搁置最久的，刚失败完（退避 1 小时就到期）的人退到队尾。原先只按池内字典序，队首几个人一旦长期查不到，每轮退避到期后又插回队首，把 `--limit` 的配额反复吃掉，队尾从没试过的人永远轮不上。

### 6.4 站点适配器

独立实现，不依赖任何客户端：

- `gfriends`：头像、别名、gfriends ID（已实现，`sources/gfriends.py`）
- `wikipedia`：简介、生日、出生地（已实现，zh + ja MediaWiki API）
- `wikidata`：生日、身高、多语言别名（已实现，必须是 `P31=Q5` 且名字对得上）
- `minnano`：生日、身高、三围、罩杯、出生地（已实现，浏览器指纹会话，仅本地）
- `javdatabase`：生日、身高、三围、英文/别名（已实现，罗马字 slug）
- `javbus`：档案、生日、身高、三围（已实现，待复核）
- `javdb`：档案、别名、头像、JavDB ID（已实现，待复核）
- `theporndb` / `avbase`：**尚未实现**，只在字段优先级与 `validate.py` 白名单里预留了名字

当前默认只开 `wikipedia, wikidata`（`scraper/cli.py` 的 `DEFAULT_SITES`，workflow 的 `sites` 输入默认值也是这两个），其余站点代码保留、需要时用 `--sites` 手动指定。2027-01-01 在 GitHub Actions 上实测（`state/last_run.json` 可查，`scraper/probe.py` 可复现）：

| 站点 | CI 可达性 | 结论 |
| --- | --- | --- |
| `gfriends` | 通（raw / jsDelivr） | 主力，头像与别名的主源（量见 §5.2） |
| `wikipedia` | CI 通；**本机 2027-01-02 实测 ja/zh 均超时**（`curl_cffi` chrome 与 `httpx` 双客户端、各 20 秒两次） | CI 里档案主力，30 个名字里 27–29 个有简介与生日，约 1.5 秒/人；适配器只取简介 + 生日 + 出生地，**不取身高/三围**。本机连不上，所以本地补档案只能靠 minnano |
| `wikidata` | 通（`wbsearchentities` + `wbgetentities`） | 30/30 命中，生日、身高、多语别名，秒级 |
| `javdatabase` | 通（CI 0.2 秒；`wp-json` 401 不可用） | 能抓，但站点用罗马字 slug，**中文名一律查不到**（`?s=三上悠亜` → 0 个 `/idols/` 链接），只有罗马字能命中。**2027-01-02 CI 实测**：`?s=Yua Mikami` → 2 个 `/idols/` 链接、链接文字就是 `Yua Mikami`，第 1 个详情页即抽出 `height 159 / bust 85 / waist 57 / hip 88 / cup G`；`--script roman` 跑了 30/30/200 三批，词序修好后命中 23% / 33% / **37%（74/200，9.7 分钟）**。=> 罗马字桶（3,004 条）唯一的可用来源，只该配 `--script roman`，别混进汉字名；字段只有身高/三围/罩杯，**没有生日和出生地** |
| `minnano` | 本地通（浏览器指纹），CI 403 | 普通 `httpx`/`curl` 在本机会被掐断 TLS 握手（`WinError 10054` / `curl: (35)`），同一台机器用浏览器却能打开——拦的是 TLS 指纹而非 IP。改用 `curl_cffi` 的 `impersonate="chrome"`（`scraper/sources/browser.py`）后首页、搜索页、演员页全部 200；2027-01-02 跑完 13,317 个假名、命中率 66.4%（`with_profile` 1,611 → 10,449）。CI 侧仍按数据中心 IP 拦，故只在本地跑：`--sites minnano --script kana,kanji`。探针里现在也带了 `minnano` 一项（用普通 HTTP 打），目的是把"CI 侧到底是 403 还是超时"落成事实 |
| `javdb` | 能连，但 0 条 | 返回 200 却是 Cloudflare 验证页或结构变化，检索不到 `/actors/` 链接；保留待复核 |
| `javbus` | 首页能过年龄 cookie，搜索 0 条 | `/searchstar/<名字>` 一律 404（GET/POST 都试过），适配器留着待复核 |
| `avbase` | SPA | Next.js 前端渲染，服务端拿不到 `/actress/` 链接 |
| `av-wiki` | 通但是作品站 | `wp-json` 能搜到条目，内容都是单部作品页，不是演员档案源 |
| `jav321` / `dmm` | 502 / 年龄验证页 | 不可用 |
| `avdbs` | 通（韩文站） | 未做适配。**2027-01-02 补测**：搜索要先走 `/w2017/api/iux_kwd_srch_log2.php?op=srch&kwd=…` 取 `seq`，再 `/menu/search.php?kwd=…&seq=…`；实测该 API 返回反爬脚本（`localStorage['ncc']` 三次刷新）或"회원가입을 하시거나 로그인을 하셔야 합니다."，**要登录，接不了** |

**换源探针的两条硬规矩**（2027-01-02 踩出来的）：

- `scraper/probe.py` 的结果只在**跑探针的那台机器/那个出口**上成立。本机家宽到 `javdatabase`/`javbus`/`avbase`/`jav321` 全部连接失败，云主机（阿里云北京、出口是白名单 envoy 代理）到这些站一律 503 —— **两者都不能代表 GitHub Actions 的出口**，验源必须在 CI 里跑。
- 所以 `workflow_dispatch` 加了 `probe_sites` 输入（§7）：填站点名这一轮就只跑探针、不碰数据。以前 `PROBE_SITES` 写死在 workflow 顶层 env，验一个源要改文件再推一次。
- 探针本身也会骗人，两处已修（2027-01-02）：**只试第一个详情链接**（javdatabase 搜索页第一个是 `/idols/?_sort_=most_favorited` 排序入口，抽不出字段 → 差点判定"这站没有三围"），以及**取链正则太宽**（`[^"]+` 把带 `?` 的排序/筛选入口也当演员页）。现在只认 `/idols/<slug>/` 形态，详情页按顺序最多试 5 个，并且把结果链接**文字**打出来（`labels` / `label_has_sample`）—— 罗马字名在结果里的词序（`Yua Mikami` 还是 `Mikami Yua`）只能靠链接文字判断，页面上"出现过这个词"说明不了什么。

除上述站点，线上没有找到其他可用且合规的公开演员档案源；再扩只能走自建缓存或购买数据。

**minnano 的本地用法**（CI 不跑）：

```powershell
.\.venv\Scripts\python.exe -m scraper.cli l2 --sites minnano --script kana,kanji --limit 1500
```

`--script kana,kanji` 只跑能按日文写法检索的桶：假名名（约 1.47 万）与汉字名（约 1.44 万）；罗马字名该站查不到，中文译名也查不到。跑完 `tools/actors_store.py pack` 已写入分片，直接 commit 即可。2027-01-02 的实测节奏是**每批 100 个**（约 3.5 分钟，一轮跑完约 8 小时），批完各自 commit + push，中途可随时中断，已写入的不会丢。

抓取要求：

- 每站独立限速，默认 1 请求/秒，可配置；**同一个站点在一轮里必须共用一个限速器**，否则等于不限速。
- 每站独立熔断，连续失败 3 次才开闸，退避 1h / 6h / 24h / 7d。
- "站点连不上或被拦" 与 "站点查了但没这个人" 必须分开：前者不动这个人的状态，后者按查空次数退避（30/90/180/365 天，见 §6.3）。
- cookie、代理、API key 只放 GitHub Actions secrets。
- 不绕过验证码；遇到验证码按站点失败处理。
- 遵守站点 robots / ToS；只抓公开资料。
- **站点之间并发、人之间串行**：各站域名与限速器都独立，`asyncio.gather` 同时打，单人的耗时从「各站相加」压到「最慢那个站」；人之间仍串行，每站的限速节奏不变。
- **整轮时间预算** `--budget-min`：到点就收尾并照常写盘。整轮只在最后 `pack()` 一次，被 CI 的 `timeout-minutes` 直接杀掉就全丢，所以预算必须比 job 超时早（workflow 用 32 分钟，job 上限 45）。
- 请求头只交给 `httpx` 自己声明 `Accept-Encoding`：手写 `gzip, deflate, br` 而环境没有 brotli 解码器时，整站会被误判成空壳页面（2027-01-01 踩过，`javdatabase` 因此假性不可用）。

### 6.5 别名：既是匹配线索，也是备用检索词

别名来自 gfriends 同一个 `key` 的其它文件名（同一个人换写法，常见的是旧芸名、改名前的写法），不是别的人，所以可以放心用来检索。

- **匹配线索（每轮都生效，零额外请求）**：适配器拿到的 `hints` 就是这个人全部别名，在搜索结果列表里除主名外也认别名。`minnano` / `javdatabase` / `javdb` 走这套。主名对上的条目永远优先，别名只作兜底 —— 否则别名那条更旧的稀疏条目会把资料更全的主条目挤掉（`_pick` 里按 `(是否主名, 重合度)` 排序）。
- **拉丁词序无关（只给 `javdatabase` 开）**：这站写"名 姓"（`Yua Mikami` ← slug `yua-mikami`），gfriends 的文件名是"姓 名"（`Akane Haruna`），两边互相都不包含，只按包含规则会把双词名字全判成查无此人（2027-01-02 实测 30 个里只中 1 个，中还是唯一的单词名 `Ami`）。`name_matches(..., latin_order_free=True)` 在**两侧都是 2–4 个纯拉丁 token** 时按 token 集合完全相等判命中，重音先折掉（`Shôko` = `Shoko`）、大小写不敏感；汉字/假名不走这条，不会被放宽。同批 30 个复查：命中 1 → 7（23.3%）。
- **备用检索词（只在主名零结果时）**：`aggregate.query_chain()` 先发主名；主名在本轮所有站点都没查到、且这人档案还缺关键项（`birthday` / `height` / `bust` / `waist` / `hip` 任一为空，见 `needs_more()`）时，再按「假名 > 罗马字 > 汉字」的顺序拿别名当检索词，最多 `--alias-queries` 个（默认 2）。汉字排最后：中文译名在日文站/英文站基本 0 命中。
- 档案已齐的人不追问别名；`--alias-queries 0` 整轮关掉。`state/last_run.json` 里 `alias_attempts` / `alias_hits` 分别记「多发了几次别名检索」和「其中几次查到东西」。

实测（本机 minnano，10 个「三围不全 + 别名带假名」的样本，2027-01-02）：改前合计补出 56 个字段，改后 61 个；唯一差别是 `三浦歩美` —— 主名检索原先查不到，现在靠别名标签被认出来，补上身高 167、胸腰臀 90 / 58 / 85、G 罩杯。这批样本里备用检索词发了 2 次、命中 0 次（单点直接把 `愛弓りょう` 当检索词时是能命中的），所以两层都保留。

## 7. 自动工作流

`.github/workflows/actor-sync.yml`：

1. checkout 本仓库。
2. 安装依赖（`httpx`、`pytest`、`curl-cffi`）。
3. 跑单测（`uv run pytest -q`，135 项）。
4. 同步 gfriends Filetree，更新 L1 索引。
5. 从工作池派生一批演员（默认 `--pool data`：扩面池无档案的 key 优先），抓 L2 档案（`--script kana,kanji` 可按语种桶收窄，给 minnano 用；`--script roman` 给 javdatabase 用）。
6. 合并新旧记录，保持字段来源优先级。
7. `tools/actors_store.py pack` 写分片。
8. `tools/validate.py` 校验。
9. **`tools/sync_readme_stats` 把文档里的规模数字刷成刚写出的数据**（条数、字节、片内范围、gzip、`stats`、两池规模、`updated_at`），修改 `README.md`、`TODO.md`、`data/Actors/README.md`。
10. 有变化才 commit（`git add -A data state README.md TODO.md`）；push 用 `git push origin HEAD:main`，被拒时 `git fetch origin main` 后 **`git reset --soft origin/main` 把本轮结果整体盖到最新 main 上**（重算派生统计后重新提交），三轮仍失败才放弃本轮。
11. 更新 `state/heartbeat.json`（闲置 30 天才写）。
12. 输出任务摘要：索引数、补全数、更新数、跳过数、各站成功/失败。

**文档自动跟随数据**：任何改变 `data/Actors/` 的路径（workflow、本地批处理脚本、手动 pack）提交前都调 `python -m tools.sync_readme_stats`，所以 README/TODO/数据格式说明里的数字不会再落后于数据。只想确认是否过期时用 `--check`（过期退出码 1）：

```powershell
python -m tools.sync_readme_stats          # 同步写盘，打印改了哪些文件
python -m tools.sync_readme_stats --check  # 只检查
```

锚点写死在脚本里；某段文档被大改导致锚点找不到时，脚本会打印「警告: 某文件里没找到锚点 [...]」并以退出码 2 结束（不阻断那一批数据提交），看到这个告警就说明文档结构与脚本需要一起改。

触发（2027-01-02 起）：

- **定时开启，两条 cron**：
  - `'10 */6 * * *'`（UTC 整点后第 10 分钟，即北京时间 02:10 / 08:10 / 14:10 / 20:10）——**主轮**：`--limit 400`、站点 `wikipedia,wikidata`。固定分钟偏移错开整点高峰，不用随机 `sleep`。
  - `'40 3 * * *'`（UTC 03:40，即北京时间 11:40）——**罗马字桶专用轮**：`--limit 200 --sites javdatabase --script roman --skip-l1`。罗马字名（3,004 条）只有 javdatabase 认，混进主轮会被 wikipedia/wikidata 的名额挤掉，所以单独排；两条 cron 同在一个 workflow 里，校验/刷文档/提交/文档门禁的逻辑不复制。实测 200 个用 9.7 分钟（`--budget-min 32`），命中 74 个；待查 2,535 条，约 13 天扫完，之后按查空冷却阶梯（30/90/180/365 天）复访。
- 定时轮顺带跑心跳（§7.2）：数据长时间没变化时靠它产生一次提交，避免公开仓 60 天无活动被停 `schedule`。
- **`push` 触发也开着（2027-01-02 放开）**：只在改抓取代码时跑一轮小批量验收 —— `scraper/**`、`tools/**`、`tests/**`、`pyproject.toml`、workflow 自身，`--limit 30`。路径里**没有 `data/`**，所以数据提交与文档提交不会自触发，不会形成循环；本地不再跑批量补档案之后，原先「两边抢 `data/` 提交」的顾虑也就不存在了。
- 想临时停掉某一条定时，把 `schedule` 里对应的 cron 行注释掉即可，`workflow_dispatch` 不受影响。改 cron 值时记得同步 `tools/round_env.py` 里的 `MAIN_CRON` / `ROMAN_CRON` —— 两边对不上会静默按主轮跑（`tests/test_round_env.py` 会把这种不一致钉出来）。
- **每条轮次跑什么，由 `tools/round_env.py` 决定**（不是 workflow 里的 `env` 表达式）：它把事件（`push` / 两条 cron / 手动）加输入算成 `LIMIT` / `SITES` / `SCRIPT` / `SKIP_L1`，写进 `GITHUB_ENV` 供 `Sync` 步骤用。这么做是因为 `schedule` 事件**没法手动触发**，参数映射写在表达式里就只能等第二天那一轮才知道写没写错；挪进 Python 后五种入口全部有单测（`tests/test_round_env.py`）。手动输入仍然优先于定时默认值。
- `workflow_dispatch` 手动指定 `limit`、`sites`、`skip_l1`、`dry_run`、`script`、`probe_sites`；默认 `limit=400`、`sites=wikipedia,wikidata`。`script` 就是 §6.3 的语种桶（`kana,kanji,roman,mix,other`），留空=除噪声外全要。
- 探针：在手动触发里把 `probe_sites` 填成站点名（如 `javdatabase,minnano`），这一轮只跑 `probe`、不做同步，校验/刷文档/心跳/提交/文档门禁全部跳过（`if: env.PROBE_SITES == ''`），结果写 `state/last_run.json` 并打在日志里。`probe_sites` 是 `workflow_dispatch` 输入，映射到 `env.PROBE_SITES`，不用改文件。
- `concurrency: actor-sync`，不取消正在跑的任务；`timeout-minutes: 45`。

### 7.1 状态文件

`state/actors.json`：

```json
{
  "version": 1,
  "names": ["..."],
  "actors": {
    "三上悠亜": {
      "last_attempt": "2027-01-01T00:00:00Z",
      "fail_streak": 0,
      "next_due": "2027-01-31T00:00:00Z"
    }
  }
}
```

三条口径：

- **键是数据 `key`，不是展示名**。记录改名时 `name` 会变、`key` 不变，用 `name` 做键迟早
  对不上数据。`tools/migrate_state_keys.py` 负责把旧文件迁过来（`--dry-run` 可先看），撞到同一个
  `key` 的多条合并、只留最近试过的那条。
- **只存被读的三个字段**：`last_attempt`（排队用）、`fail_streak`、`next_due`。早先还写
  `fields_hash` / `last_ok`，全仓没人读，纯占体积；2027-01-02 去掉这两项后文件从 3.15 MB 降到 2.18 MB。
- **收尾清孤儿**：每轮 `sync_l2` 结束调 `State.prune()`，删掉「数据里没有、种子名单里也没有」
  的键，条数记在 stats 的 `state_pruned` 里。种子名单里的名字不算孤儿 —— 它们还要重试。

2027-01-02 迁移前实测 15,457 条状态里有 219 条对不上记录，全部是种子名单里从未入库的名字
（`priority.txt` 写繁體、数据里是日文新字体，`key_of()` 不做繁简归一，两边就不是同一个 `key`）。
这是**已知限制**：真要统一得加繁简/异体字映射表，而换映射会改动所有记录的主键、等于重排 48 片，
暂不做；写入数据时一律以数据里的写法为准。

`state/sites.json`：

```json
{
  "version": 1,
  "sites": {
    "wikipedia": {
      "last_ok": "2027-01-02T08:14:50Z",
      "fail_streak": 0,
      "skip_until": null
    }
  }
}
```

口径：**它只描述「上一轮实际参与抓取的站点」，不是站点审计历史**。每轮 `sync_l2` 收尾调
`State.keep_sites(sites)`，把不在本轮 `--sites` 里的条目删掉（条数记在 stats 的 `stale_sites`）。
熔断状态（`fail_streak` / `skip_until`）只在"这一站还在用"时才有意义，留着不在用的站点会把
不同运行方式的历史混在一起 —— 本机 `--sites minnano --script kana,kanji` 跑一轮，会把 `minnano` 的
`last_ok` 写在 CI 从未成功过的条目旁、还把 `fail_streak` 清零，看文件会以为"CI 里 minnano 是好的"。
站点能不能用属于**验证结论**，应写在 §6.4；`sites.json` 只反映此刻的运行态。

### 7.2 心跳

GitHub 公开仓 60 天无活动会自动停用 `schedule`。本仓库如果公开，必须加心跳：

- `tools/heartbeat.py` 在每轮 workflow 里跑，但**只有仓库最近 30 天没有新提交时才写** `state/heartbeat.json`，让同一 job 的提交步骤有东西可提交。
- 判断依据是 HEAD 的提交时间（`git log -1 --format=%ct`），不是心跳文件自己的写入时间 —— 后者每轮都被改写，用它判断等于永远"刚更新过"。
- 平时数据同步本身就在提交，心跳完全不参与，避免每 6 小时多出一个纯心跳提交（那会变成一年 1,460 个噪声提交）。
- 需要手工补活时：`python tools/heartbeat.py --force`。
- 缺口：GitHub 一旦真的停用了 `schedule`，心跳就没机会运行了 —— 它只能防"数据长时间没变化"这一种停用原因。

如果仓库私有，官方 60 天规则不适用，但仍保留心跳，防止其他原因导致的长期停摆。

### 7.3 Secrets

| Secret / 变量 | 用途 |
|---|---|
| `PROXY_URL` | 出口代理。`scraper/sources/base.py` 会读它（退回 `HTTPS_PROXY` / `ALL_PROXY`），本地跑被 SNI 掐断的站点、或 CI 走住宅代理都靠它 |
| `JAVDB_COOKIE` | JavDB 需要时注入（适配器目前未取用） |
| `THEPORNDB_API_KEY` | ThePornDB API（后续） |
| 其他站点 cookie | 按需注入 |

本仓库提交使用 `GITHUB_TOKEN`，权限 `contents: write`。本机推送用 SSH（`git@github.com:zm3788/gfriends-info.git`），不走 PAT。

## 8. API 设计

API 阶段用 Cloudflare Worker，只读。

### 8.1 查询

```http
GET /v1/actors/{key}
```

返回：

```json
{
  "schema": 2,
  "updated_at": "2027-01-01T00:00:00Z",
  "actor": { "...": "..." }
}
```

```http
GET /v1/actors?key=三上悠亜&key=...   # 最多 100
```

按分片分组读取，同一个分片只取一次。

```http
GET /v1/search?q=...&limit=20
```

先查 `data/search/alias-XX.json`，再回查演员记录。

```http
GET /v1/avatars/{key}
```

302 到最佳头像 URL；不代理图片，避免流量成本。

### 8.2 缓存

- 分片在 Worker 边缘缓存 1 小时。
- `index.json` 缓存 5 分钟。
- 返回 ETag；支持 `If-None-Match`。
- 数据更新后最多 1 小时生效，可接受。

### 8.3 限流

- 无鉴权：60 次/分钟/IP。
- 批量接口单独限流，最多 100 个 key/次。
- 超限返回 `429` 和 `Retry-After`。

## 9. 实施阶段

### 阶段 0：方案与首批名单（已完成）

- 本 README。
- 从 AllMovies 生成 `data/seed/priority.txt`，共 3,391 个名字。
- `tools/seed_from_allmovies.py`、`data/seed/meta.json`、`data/seed/README.md`。

### 阶段 1：数据格式与工具（已完成）

- `data/Actors/README.md`：数据格式规范（分桶参考实现、写入顺序、读取校验），现为 `schema 2`。
- `tools/actors_store.py`：bucket / pack / unpack / check，原子写、index 最后写、片数变少删孤片。
- `tools/validate.py`：字段类型、范围、日期格式、来源白名单、别名与 name 互斥。
- `tests/test_actors_store.py`：15 个用例（分片可逆、篡改检测、优先级合并、坏值拦截等）。

### 阶段 2：L1 gfriends 索引（已完成）

- `scraper/sources/gfriends.py`：读 `Filetree.json`（取索引时 jsDelivr 优先、raw 兜底），按基本名归并；记录里的 `image_urls` 一律写 raw GitHub（2027-01-02 起，`tools/migrate_image_host.py` 负责把存量地址换过去）。
- 实跑产出的记录全部带头像；当前总条数见 §5.2（后续新增记录来自档案与别名）。

### 阶段 3：L2 档案抓取（进行中）

- 适配器：`wikipedia`、`wikidata`、`minnano`、`javdatabase`、`javbus`、`javdb`，另有 `scraper/sources/generic.py`（通用标签抽取器）与 `probe.py`（站点探针）。
- 实测结果：`wikipedia` 30 个名字命中 27–29（约 1.5 秒/人）；`wikidata` 30/30（生日、身高、多语别名，秒级）；`minnano` 本地 360 个假名命中 277（约 2 秒/人）；`javdatabase` 30 个名字 0 命中（中文名对不上罗马字 slug）；`javbus` 搜索一律 404；`javdb` 200 但是 Cloudflare 验证页。
- `with_profile` 从 0 → 510（CI 阶段），再由本地 minnano 补到 §5.2 的当前值（2027-01-02，136 批 / 13,317 个假名 / 命中率 66.4%），`field_sources` 逐字段记录归属。
- 修掉四个一开始就带着的问题：适配器把网络错误 `except` 掉（导致"整站被墙"被记成"查无此人"）、`--limit` 先截名单再筛到期（固定前 N 人反复跑）、每站每次抓取新建限速器（等于不限速）、请求头手写 `Accept-Encoding: …br` 而环境无 brotli 解码器（整站被当空壳页，`javdatabase` 因此假性不可用）。
- 2027-01-01 追加：`minnano` 改用 `curl_cffi` 浏览器指纹会话后可抓，新增按名字筛（当时的 `--kana-only`，2027-01-02 换成 `--script` 语种桶，见 §6.3）。
- 2027-01-02 追加：别名接进检索 —— 一是作为匹配线索（适配器在结果列表里除主名外也认别名，零额外请求），二是主名零结果且档案缺关键项时当备用检索词（默认最多 2 个，见 §6.5，实测见 §6.5 末段）。
- 2027-01-02 追加：工作池分语种桶 + 噪声出池 + 查空冷却阶梯（§6.3），修掉"同一批查不到的名字每 7 天重扫一遍"和"`--limit` 被查不到的名字吃满"两个问题。

### 阶段 4：工作流（已跑通）

- `.github/workflows/actor-sync.yml`：单测 → 同步 → 校验 → 心跳 → 有变化才提交；`schedule` 2027-01-01 停过、**2027-01-02 恢复（每 6 小时一轮）**，`push` 触发同日放开（改抓取代码时跑 30 个名字），`workflow_dispatch` 一直可用（见 §7 触发）。
- 默认 `--limit 400`、站点 `wikipedia,wikidata`（约 10 分钟）；`push` 触发走 `--limit 30` 的小批量验收。
- `state/actors.json`（每人抓取状态与 7 天复议）、`state/sites.json`（连续 3 次失败才熔断，退避 1h/6h/24h/7d）、`state/heartbeat.json`（闲置 30 天才写）。
- `state/last_run.json`：每轮结果与站点健康度。Actions 运行日志需要授权才能下载，所以诊断信息跟着数据一起提交，raw 上可直接看。
- 提交步骤用 `git push origin HEAD:main`，被拒时不 rebase，而是 `git reset --soft origin/main` + `sync_readme_stats` 重算后重新提交（早期用裸 `git push` + `git pull --rebase`，在游离 HEAD 下重试三次即失败；后来改成 rebase，但数据分片是单行 JSON，另一轮动过同一片就必然冲突，`--abort` 后重试三次等于把整轮丢掉 —— 2027-01-02 手动批次与 push 批次撞车，7 条命中因此丢失）。

### 阶段 5：只读 API（未开始）

- Cloudflare Worker，单查 / 批量 / 搜索 / 头像跳转 / 健康检查。
- 边缘缓存、ETag、CORS、限流。
- 独立部署，数据提交不触发 API 重新部署。

### 阶段 6：验收

- 数据：`index.json` 正确；分片 sha256/bytes/count 正确；key 唯一；total 正确。
- 工作流：手动 dispatch 能提交；无变化不提交；失败不提交坏数据；心跳能补。
- API：单查、批量、搜索、404、429、ETag 正常。
- 规模：L1 全量可跑；L2 增量可控。

## 10. 风险与边界

- 站点可达性已实测（§6.4）：CI 只有 `wikipedia`、`wikidata` 稳定可用，`minnano` 只能在本地跑，`javdb`/`javbus`/`javdatabase` 命中为 0。覆盖率提升受限于此，不是抓取速度问题。
- 公开仓有 60 天定时停用规则；心跳必须保留。
- gfriends 全部候选演员的全量档案抓取成本很高，一期只做索引 + 重点档案。
- 演员名有歧义时跳过，不硬匹配；靠 `provider_ids` 和别名提高命中率。
- 数据会过期；每人 30 天内不重复抓，站点回答"没这个人"按 7 天后再问，失败保留旧记录，不删除。
- 站点反爬、验证码、地区限制都可能失败；按站点熔断，不影响其他来源（熔断只暂停该站，已写入分片的数据不受影响）。
- 数据公开时注意来源站点条款和署名要求；不发布 `raw` 页面和 cookie。
- API 阶段如果流量大，GitHub raw 可能限流；需要 CDN/边缘缓存或迁移到 R2。

## 11. 已拍板与待拍板

### 已拍板

1. 项目分三期：一期静态数据与档案抓取，二期演员写真元数据，三期只读 API；**API 不在一期做**，也不在二期做。
2. 仓库名 `zm3788/gfriends-info`，且为**公开仓**（数据公开、secrets 只放 Actions）。
3. 默认档案站点为 `wikipedia, wikidata`；`minnano` 走本地补；其余站点保留代码、不默认启用。
4. 数据形态 `schema 2` + `fnv1a32-mod` + 48 片，客户端按 `index.json` 读 `shard_count`，不写死 48。
5. **`priority.txt` 只是建库初期的一次性种子，不是常驻抓取队列**（2027-01-01 拍板）。抓完即退休，工作池改为从已发布数据派生（§6.3）。
6. **Actions 触发：停过又全部恢复**。2027-01-01 曾把定时与 `push` 触发全停、改成本地每批 100 个跑；2027-01-02 本地不再跑批量、冲突消失后，恢复定时（每 6 小时一轮、整点后第 10 分钟、自动补心跳），并放开 `push` 触发（只认抓取代码路径，跑 30 个名字，`data/` 不在路径里所以不会自触发）。
7. **每次进度反馈由用户主动问，不挂定时主动汇报**（2027-01-02 拍板）。

### 待拍板

1. ~~扩面池 1.3 万个假名名字的抓取节奏~~：**已拍板并跑完**（本地每批 100 个、批完 commit + push，136 批 / 13,317 个 / 13 小时，2027-01-02 结束）。
2. 覆盖率怎么继续往上走：扩面池按语种桶拆开后，**汉字名 14,396 条是最大的一块**，minnano 按汉字名能查到（2027-01-02 实测 12 抽 6 中），但要本地批跑（CI 403）；罗马字名 3,004 条**已排进每天一次的专用轮**（javdatabase，命中 37%，待查 2,535 条约 13 天跑完，见 §7）；真正查不到的是中文译名，得等付费/自建数据源（`avdbs` 需登录，已排除）。
3. 三期 API 开工时机：`with_profile` 现在约 32%（见 §5.2），是等某个阈值还是随时开工（已挪到二期写真元数据之后）。
4. ~~`image_urls` 的主地址要不要写成 raw GitHub~~：**已定**（2027-01-02）：主地址改 raw GitHub，jsDelivr 不再出现在记录里。理由是 jsDelivr 按文件缓存分支内容、部分图片还会 301 回 raw，HEAD 与 GET 行为还不一致；客户端需要 CDN 时把 host 换回去即可，路径完全一致（`tools/migrate_image_host.py` 就是做这个替换的）。

## 12. 数据服务契约

本仓库承诺：

- `data/Actors/index.json` 符合 `schema` / `algorithm` / `shard_count`。
- 每片符合 `bytes` / `sha256` / `count`。
- 全量符合 `total` / `count` / `key` 唯一。
- 记录字段符合第 5.2 节。
- 不发布 `raw`，不发布图片二进制。
- `key` 稳定；改名只更新 `name` 和 `aliases`，不换 `key`。
- `updated_at` 使用 UTC ISO。

消费方只需要：

- 按 `index.json` 读取，不写死片数。
- 全量校验通过再使用。
- 按 `key` 或别名查询。
- 自己处理缓存、合并和业务字段。

---

实现时按本仓库自己的节奏推进；本方案不涉及任何客户端项目。
