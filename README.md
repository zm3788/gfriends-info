# gfriends-info

独立的演员资料数据服务：自动抓取、聚合、发布演员资料 JSON，二期补演员写真元数据，三期再加只读查询接口。

- 状态：一期已上线并完成首轮覆盖率冲刺。`data/Actors/` 发布 **32,702 条 / 48 片 / 23,766,909 B（约 22.7 MiB）**，其中 `with_profile=10,449`、`with_avatar=32,555`、`with_alias=9,996`（2027-01-02 实测）。本地 `minnano` 分 136 批补完 13,317 个假名名字，`with_profile` 从 1,611 升到 10,449；`wikipedia`、`wikidata` 的 Actions 定时任务目前**已停用**，只剩手动 dispatch（见 §7）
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

**不要用 jsDelivr 的 `@main`**：它按文件缓存分支内容，机器人一提交就出现 `index.json` 是新版、分片还是旧版，`sha256` 校验必然失败（2027-01-01 实测 jsDelivr 停在首版 `with_profile=0`，raw 已是 68）。一定要用它，就把地址钉到某个 commit sha。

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
- 写入顺序：分片 → 状态 → 最后 `index.json`
- `index.json` 是数据更新的提交点
- 分片数变更会重排所有 key；客户端不要写死 48，按 `index.json` 的 `shard_count` 计算

`index.json`：

```json
{
  "schema": 1,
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

### 5.2 演员记录

| 字段 | 类型 | 说明 |
|---|---|---|
| `key` | string | 稳定键，分片用；生成后不再改 |
| `name` | string | 当前展示名，允许后续修正 |
| `aliases` | string[] | 别名，不含 `name` |
| `gender` | string | `female` / `male` / `unknown`，缺省不写 |
| `birthday` | string | `YYYY-MM-DD` |
| `birthplace` | string | 出生地 |
| `height` | number | cm |
| `bust` | number | cm |
| `waist` | number | cm |
| `hip` | number | cm |
| `cup` | string | A–K |
| `overview` | string | 简介 |
| `tagline` | string | 短句 |
| `image_urls` | string[] | 头像 URL，不存图片文件 |
| `provider_ids` | object | 站点 → 站点内 ID |
| `source_urls` | object | 站点 → 页面地址 |
| `field_sources` | object | 字段 → 实际来源站点 |
| `updated_at` | string | UTC ISO |

规则：

- 空字段省略，不写 `null`。
- `key` 是身份，`name` 是展示名；改名时保留 `key`，旧名并入 `aliases`。
- `aliases` 永远取并集，不因某次抓取失败而删除。
- 不发布 `raw` 站点快照。
- 头像只存 URL；gfriends 图片优先写 jsDelivr 地址，raw GitHub 作备用。
- `provider_ids` 用于同名演员消歧。

### 5.3 字段来源优先级

实际顺序就是 `scraper/models.py` 里的三个元组，改代码即改优先级：

| 字段 | 优先来源（左高右低） |
|---|---|
| 生日、身高、三围、罩杯、出生地（`PROFILE_FIELDS`） | `minnano > javdb > javdatabase > avbase > javbus > wikidata > wikipedia > theporndb` |
| 简介、短句（`OVERVIEW_FIELDS`） | `wikipedia > theporndb > javdb > avbase > wikidata > javdatabase` |
| 头像（`image_urls`） | `gfriends > javdb > theporndb > avbase > javbus > wikidata` |
| 别名 | 所有来源取并集，不看优先级 |

规则：已有字段来自更高优先级来源时不覆盖；同优先级来源可以更新值；新来源优先级更高才替换。

注意 `minnano` 名义上是档案第一优先，但它**只在本地跑**（§6.4），CI 里实际写档案的主力在历史上是 `wikipedia` 与 `wikidata`；本地跑过 minnano 的记录，之后 CI 的 wikipedia 数据不会把 minnano 已填的值改回去。实测口径（2027-01-02，`data/Actors` 全量统计 `field_sources`）：档案类字段来自 `minnano` 的有 65,845 处，来自 `wikipedia` 的只有 308 处、`wikidata` 292 处 —— 也就是说 `with_profile` 的 10,449 条**几乎全部是 minnano 的功劳**，wikipedia 只补了简介与少量生日。

## 6. 数据来源与抓取策略

### 6.1 两层数据

| 层 | 内容 | 规模 | 更新方式 |
|---|---|---|---|
| L1 索引层 | 名字、别名、头像 URL、gfriends ID | 10.8 万头像条目 → 归并后 **32,555** 条入库（现总数 32,702，含后续新增） | 手动 dispatch 时随 sync 刷新 Filetree |
| L2 档案层 | 生日、身高、三围、出生地、简介 | 已补 **10,449** 条（`with_profile`，占全库 32%） | 本地跑 minnano（主力）+ dispatch 时抓 wikipedia/wikidata |

L1 是基础服务，成本低、覆盖广。
L2 是增值服务，按优先级逐步补，不追求一次抓完全部候选演员。

### 6.2 gfriends 索引

- gfriends `Filetree.json` 当前约 10.8 万个头像条目、总大小约 10.39 GB。
- 官方 `TotalNum` 徽章写 104,746，这是头像数量，不是演员人数。
- 只读 `Filetree.json`，不下载图片。
- 从路径和文件夹名提取演员名、别名、头像 URL。
- 同一演员多张图时，`image_urls` 保留多张，第一张为主头像。
- 头像 URL 优先使用 jsDelivr：
  `https://cdn.jsdelivr.net/gh/gfriends/gfriends@master/Content/...`
  raw GitHub 地址作为备用。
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
| 扩面池 `expand` | 数据里任一档案字段都为空的 key | 补覆盖率，池子随补齐而缩小 | 22,253（假名那部分已抓完，剩下的全是中文译名/罗马字名） |
| 复核池 `refresh` | 已有档案的 key | 定期回看源站字段变化，`next_due` 30 天 | 10,449 |

排池规则：扩面池在前、复核池在后；扩面池内部按「单人名 → `A(B、C)` 多人合串」分组，同组按 key 字典序，保证同一份数据顺序稳定、批次可断点续跑，并让命中率高的一批先跑。

- 数据完全为空（冷启动）时自动退回种子名单；
- 需要复刻早期行为时用 `--pool seed` 显式指定老名单；
- 名单的生成口径、清洗规则见 `data/seed/README.md`，生成脚本 `tools/seed_from_allmovies.py`，元数据 `data/seed/meta.json`。

实测口径（2027-01-01）：扩面池随机抽 30 个干净假名名字，minnano 命中 17 个（57%），单条约 1.8 秒；多人合串（337 个）基本必然查无此人，所以排在最后。

**2027-01-02 首轮扩面结果**：本地按每批 100 个假名跑完 136 批（13,317 个名字，回滚 0 批），假名部分的工作池被判定为空、循环自行退出。实际命中率 **66.4%**（8,838 个新增档案 / 13,317），远高于抽样估计的 57%；单批耗时 190–255 秒。`with_profile` 1,611 → 10,449。

现在的扩面池剩 22,253 个 key，**全部是非假名（中文译名、罗马字名）**，minnano 按名字检索几乎必然 0 命中。也就是说：继续用 minnano 已挤不出覆盖率，要么换能按中文名/罗马字检索的源，要么另找数据源（见 §11）。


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
| `gfriends` | 通（raw / jsDelivr） | 主力，32,555 条头像与别名 |
| `wikipedia` | CI 通；**本机 2027-01-02 实测 ja/zh 均超时**（`curl_cffi` chrome 与 `httpx` 双客户端、各 20 秒两次） | CI 里档案主力，30 个名字里 27–29 个有简介与生日，约 1.5 秒/人；适配器只取简介 + 生日 + 出生地，**不取身高/三围**。本机连不上，所以本地补档案只能靠 minnano |
| `wikidata` | 通（`wbsearchentities` + `wbgetentities`） | 30/30 命中，生日、身高、多语别名，秒级 |
| `javdatabase` | 通（搜索页 20 个 `/idols/` 链接） | 能抓，但站点用罗马字 slug，中文名匹配经常失败，实测 30 个名字 0 命中；不进默认站点 |
| `minnano` | 本地通（浏览器指纹），CI 403 | 普通 `httpx`/`curl` 在本机会被掐断 TLS 握手（`WinError 10054` / `curl: (35)`），同一台机器用浏览器却能打开——拦的是 TLS 指纹而非 IP。改用 `curl_cffi` 的 `impersonate="chrome"`（`scraper/sources/browser.py`）后首页、搜索页、演员页全部 200；2027-01-02 跑完 13,317 个假名、命中率 66.4%（`with_profile` 1,611 → 10,449）。CI 侧仍按数据中心 IP 拦，故只在本地跑：`--sites minnano --kana-only` |
| `javdb` | 能连，但 0 条 | 返回 200 却是 Cloudflare 验证页或结构变化，检索不到 `/actors/` 链接；保留待复核 |
| `javbus` | 首页能过年龄 cookie，搜索 0 条 | `/searchstar/<名字>` 一律 404（GET/POST 都试过），适配器留着待复核 |
| `avbase` | SPA | Next.js 前端渲染，服务端拿不到 `/actress/` 链接 |
| `av-wiki` | 通但是作品站 | `wp-json` 能搜到条目，内容都是单部作品页，不是演员档案源 |
| `jav321` / `dmm` | 502 / 年龄验证页 | 不可用 |
| `avdbs` | 通（韩文站） | 未做适配；若后续要接，需按韩文名检索 |

除上述站点，线上没有找到其他可用且合规的公开演员档案源；再扩只能走自建缓存或购买数据。

**minnano 的本地用法**（CI 不跑）：

```powershell
.\.venv\Scripts\python.exe -m scraper.cli l2 --sites minnano --kana-only --limit 1500
```

`--kana-only` 只处理名字带假名的记录：库里 32,702 条中有约 1.36 万条是假名名，中文译名与罗马字名该站查不到。跑完 `tools/actors_store.py pack` 已写入分片，直接 commit 即可。2027-01-02 的实测节奏是**每批 100 个**（约 3.5 分钟，一轮跑完约 8 小时），批完各自 commit + push，中途可随时中断，已写入的不会丢。

抓取要求：

- 每站独立限速，默认 1 请求/秒，可配置；**同一个站点在一轮里必须共用一个限速器**，否则等于不限速。
- 每站独立熔断，连续失败 3 次才开闸，退避 1h / 6h / 24h / 7d。
- "站点连不上或被拦" 与 "站点查了但没这个人" 必须分开：前者不动这个人的状态，后者按 7 天再问一次。
- cookie、代理、API key 只放 GitHub Actions secrets。
- 不绕过验证码；遇到验证码按站点失败处理。
- 遵守站点 robots / ToS；只抓公开资料。
- 单轮限时 25–30 分钟，抓不完提交已完成部分。
- 请求头只交给 `httpx` 自己声明 `Accept-Encoding`：手写 `gzip, deflate, br` 而环境没有 brotli 解码器时，整站会被误判成空壳页面（2027-01-01 踩过，`javdatabase` 因此假性不可用）。

## 7. 自动工作流

`.github/workflows/actor-sync.yml`：

1. checkout 本仓库。
2. 安装依赖（`httpx`、`pytest`、`curl-cffi`）。
3. 跑单测（`uv run pytest -q`，38 项）。
4. 同步 gfriends Filetree，更新 L1 索引。
5. 从工作池派生一批演员（默认 `--pool data`：扩面池无档案的 key 优先），抓 L2 档案（`--kana-only` 可把池子收窄到假名名，给 minnano 用）。
6. 合并新旧记录，保持字段来源优先级。
7. `tools/actors_store.py pack` 写分片。
8. `tools/validate.py` 校验。
9. **`tools/sync_readme_stats` 把文档里的规模数字刷成刚写出的数据**（条数、字节、片内范围、gzip、`stats`、两池规模、`updated_at`），修改 `README.md`、`TODO.md`、`data/Actors/README.md`。
10. 有变化才 commit（`git add -A data state README.md TODO.md`）；push 用 `git push origin HEAD:main`，冲突时 `git fetch origin main` 后 rebase 到该分支重试，三轮仍失败才放弃本轮。
11. 更新 `state/heartbeat.json`（闲置 30 天才写）。
12. 输出任务摘要：索引数、补全数、更新数、跳过数、各站成功/失败。

**文档自动跟随数据**：任何改变 `data/Actors/` 的路径（workflow、本地批处理脚本、手动 pack）提交前都调 `python -m tools.sync_readme_stats`，所以 README/TODO/数据格式说明里的数字不会再落后于数据。只想确认是否过期时用 `--check`（过期退出码 1）：

```powershell
python -m tools.sync_readme_stats          # 同步写盘，打印改了哪些文件
python -m tools.sync_readme_stats --check  # 只检查
```

锚点写死在脚本里；某段文档被大改导致锚点找不到时，脚本会打印「警告: 某文件里没找到锚点 [...]」并以退出码 2 结束（不阻断那一批数据提交），看到这个告警就说明文档结构与脚本需要一起改。

触发（2027-01-01 起已改）：

- **默认不自动运行**：`schedule` 与 `push` 触发都已在 workflow 里注释掉，只剩 `workflow_dispatch`。原因是远端机器人与本地补档案会同时写 `data/` 抢提交，而且每 6 小时白跑一轮命中率低的站点。
- 需要恢复自动跑时，把注释掉的 `schedule: '0 */6 * * *'`（`--limit 400`）与 `push`（`scraper/**`、`tools/**`、`tests/**`、`pyproject.toml`、workflow 自身改动时跑 30 个名字）放回 `on:` 里即可。
- `workflow_dispatch` 手动指定 `limit`、`sites`、`skip_l1`、`dry_run`、`kana_only`；默认 `limit=400`、`sites=wikipedia,wikidata`。
- 探针：把 `env.PROBE_SITES` 临时填成站点名，这一轮只跑 `probe`、不做同步（结果写 `state/last_run.json`）。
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
      "last_ok": "2027-01-01T00:00:00Z",
      "fail_streak": 0,
      "next_due": "2027-01-31T00:00:00Z",
      "fields_hash": "..."
    }
  }
}
```

`state/sites.json`：

```json
{
  "version": 1,
  "sites": {
    "javdb": {
      "last_ok": "2027-01-01T00:00:00Z",
      "fail_streak": 0,
      "skip_until": null
    }
  }
}
```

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
  "schema": 1,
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

## 9. 数据规模

现场实测（2027-01-01，`data/Actors/` 当前版本，紧凑 JSON、48 分片、不存 `raw` 和图片二进制）：

| 项 | 实测值 |
|---|---|
| 记录数 | 32,702（`with_profile=10,449`、`with_avatar=32,555`、`with_alias=9,996`） |
| 分片 | 48 片，每片 611–734 条 |
| raw 总计 | 23,766,909 B ≈ 22.7 MiB |
| 单片 raw | 435,803 – 535,317 B（约 426–523 KiB） |
| 48 片 gzip 合计 | 2,374,122 B ≈ 2.3 MiB |
| `index.json` | 6,344 B |

说明：

- 单片 0.42–0.52 MiB，已接近「每片 500 KiB 以内」的建议线；再往上补档案建议把片数从 48 提到 96。
- 档案字段（`with_profile`）从 1,611 补到 10,449 时，总大小从约 20.0 MiB 涨到 22.7 MiB，每条档案约 400 B 量级（取决于简介长度）。
- 不存图片二进制，仓库不会变成 10 GB；但每轮更新都会改写分片，Git 历史会慢慢增长，后续可按年做数据快照或迁移到 R2。
- 客户端能接受的下载量参考：拉全量 48 片 ≈ 22.7 MiB（gzip 后 ≈ 2.3 MiB）；只查一个人只需 `index.json` + 1 片 ≈ 0.45 MiB。


## 10. 实施阶段

### 阶段 0：方案与首批名单（已完成）

- 本 README。
- 从 AllMovies 生成 `data/seed/priority.txt`，共 3,391 个名字。
- `tools/seed_from_allmovies.py`、`data/seed/meta.json`、`data/seed/README.md`。

### 阶段 1：数据格式与工具（已完成）

- `data/Actors/README.md`：schema 1 规范（分桶参考实现、写入顺序、读取校验）。
- `tools/actors_store.py`：bucket / pack / unpack / check，原子写、index 最后写、片数变少删孤片。
- `tools/validate.py`：字段类型、范围、日期格式、来源白名单、别名与 name 互斥。
- `tests/test_actors_store.py`：15 个用例（分片可逆、篡改检测、优先级合并、坏值拦截等）。

### 阶段 2：L1 gfriends 索引（已完成）

- `scraper/sources/gfriends.py`：读 `Filetree.json`（jsDelivr 优先，raw 兜底），按基本名归并。
- 实跑产出 32,555 条记录，全部带头像；现在总数 32,702（后续新增记录来自档案与别名）。

### 阶段 3：L2 档案抓取（进行中）

- 适配器：`wikipedia`、`wikidata`、`minnano`、`javdatabase`、`javbus`、`javdb`，另有 `scraper/sources/generic.py`（通用标签抽取器）与 `probe.py`（站点探针）。
- 实测结果：`wikipedia` 30 个名字命中 27–29（约 1.5 秒/人）；`wikidata` 30/30（生日、身高、多语别名，秒级）；`minnano` 本地 360 个假名命中 277（约 2 秒/人）；`javdatabase` 30 个名字 0 命中（中文名对不上罗马字 slug）；`javbus` 搜索一律 404；`javdb` 200 但是 Cloudflare 验证页。
- `with_profile` 从 0 → 510（CI 阶段），再由本地 minnano 补到 **10,449**（2027-01-02，136 批 / 13,317 个假名 / 命中率 66.4%），`field_sources` 逐字段记录归属。
- 修掉四个一开始就带着的问题：适配器把网络错误 `except` 掉（导致"整站被墙"被记成"查无此人"）、`--limit` 先截名单再筛到期（固定前 N 人反复跑）、每站每次抓取新建限速器（等于不限速）、请求头手写 `Accept-Encoding: …br` 而环境无 brotli 解码器（整站被当空壳页，`javdatabase` 因此假性不可用）。
- 2027-01-01 追加：`minnano` 改用 `curl_cffi` 浏览器指纹会话后可抓，新增 `--kana-only` 把名单收窄到假名名。

### 阶段 4：工作流（已跑通）

- `.github/workflows/actor-sync.yml`：单测 → 同步 → 校验 → 心跳 → 有变化才提交；**2027-01-01 起 `schedule` 与 `push` 触发已注释停用**，只留 `workflow_dispatch`（原因见 §7 触发）。
- 默认 `--limit 400`、站点 `wikipedia,wikidata`（约 10 分钟）；push 触发原设计的 30 个名字小批量已随 push 触发一起停用。
- `state/actors.json`（每人抓取状态与 7 天复议）、`state/sites.json`（连续 3 次失败才熔断，退避 1h/6h/24h/7d）、`state/heartbeat.json`（闲置 30 天才写）。
- `state/last_run.json`：每轮结果与站点健康度。Actions 运行日志需要授权才能下载，所以诊断信息跟着数据一起提交，raw 上可直接看。
- 提交步骤用 `git push origin HEAD:main` 并在失败时 `git fetch origin main` 后 rebase（早期用裸 `git push` + `git pull --rebase`，在游离 HEAD 下重试三次即失败，曾丢掉一整轮抓取结果）。

### 阶段 5：只读 API（未开始）

- Cloudflare Worker，单查 / 批量 / 搜索 / 头像跳转 / 健康检查。
- 边缘缓存、ETag、CORS、限流。
- 独立部署，数据提交不触发 API 重新部署。

### 阶段 6：验收

- 数据：`index.json` 正确；分片 sha256/bytes/count 正确；key 唯一；total 正确。
- 工作流：手动 dispatch 能提交；无变化不提交；失败不提交坏数据；心跳能补。
- API：单查、批量、搜索、404、429、ETag 正常。
- 规模：L1 全量可跑；L2 增量可控。

## 11. 风险与边界

- 站点可达性已实测（§6.4）：CI 只有 `wikipedia`、`wikidata` 稳定可用，`minnano` 只能在本地跑，`javdb`/`javbus`/`javdatabase` 命中为 0。覆盖率提升受限于此，不是抓取速度问题。
- 公开仓有 60 天定时停用规则；心跳必须保留。
- gfriends 全部候选演员的全量档案抓取成本很高，一期只做索引 + 重点档案。
- 演员名有歧义时跳过，不硬匹配；靠 `provider_ids` 和别名提高命中率。
- 数据会过期；每人 30 天内不重复抓，站点回答"没这个人"按 7 天后再问，失败保留旧记录，不删除。
- 站点反爬、验证码、地区限制都可能失败；按站点熔断，不影响其他来源（熔断只暂停该站，已写入分片的数据不受影响）。
- 数据公开时注意来源站点条款和署名要求；不发布 `raw` 页面和 cookie。
- API 阶段如果流量大，GitHub raw 可能限流；需要 CDN/边缘缓存或迁移到 R2。

## 12. 已拍板与待拍板

### 已拍板

1. 项目分三期：一期静态数据与档案抓取，二期演员写真元数据，三期只读 API；**API 不在一期做**，也不在二期做。
2. 仓库名 `zm3788/gfriends-info`，且为**公开仓**（数据公开、secrets 只放 Actions）。
3. 默认档案站点为 `wikipedia, wikidata`；`minnano` 走本地补；其余站点保留代码、不默认启用。
4. 数据形态 `schema 1` + `fnv1a32-mod` + 48 片，客户端按 `index.json` 读 `shard_count`，不写死 48。
5. **`priority.txt` 只是建库初期的一次性种子，不是常驻抓取队列**（2027-01-01 拍板）。抓完即退休，工作池改为从已发布数据派生（§6.3）。
6. **停用 Actions 的定时与 push 触发，改成本地跑**（2027-01-01 拍板）：远端机器人与本地脚本同时写 `data/` 会抢提交，且定时跑命中的站点很差；本地按每批 100 个、批完各 commit + push。
7. **每次进度反馈由用户主动问，不挂定时主动汇报**（2027-01-02 拍板）。

### 待拍板

1. ~~扩面池 1.3 万个假名名字的抓取节奏~~：**已拍板并跑完**（本地每批 100 个、批完 commit + push，136 批 / 13,317 个 / 13 小时，2027-01-02 结束）。
2. 覆盖率怎么继续往上走：扩面池剩下的 22,253 个 key 全是中文译名/罗马字名，minnano 按名字检索基本 0 命中。要提覆盖率得换能按中文名检索的源、或接付费/自建数据源（`avdbs` 按韩文名可试）。
3. 三期 API 开工时机：`with_profile` 现在 10,449 / 32,702 ≈ 32%，是等某个阈值还是随时开工（已挪到二期写真元数据之后）。
4. `image_urls` 的主地址要不要写成 raw GitHub（或补第二域名）：jsDelivr 对部分图片会 301 到 raw、行为按文件而异，HEAD 与 GET 也不一致；目前数据保持 jsDelivr 主地址 + raw 写进 `source_urls` 备用，客户端需能跟随跳转。

> 2027-01-02 曾把“jsDelivr / raw 全部超时、只有 gcore 可用”写进 §14，重测无法复现，该结论已作废（见 §14 的更正说明）。

## 13. 数据服务契约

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

## 14. 落地记录（2027-01-01）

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

**2027-01-02 复测（纠正 2027-01-01 的错误结论）**：当天一度测得 `cdn.jsdelivr.net`、`fastly.jsdelivr.net`、`raw.githubusercontent.com` 全部超时，据此写成“只有 gcore 可用”，**这个结论不可复现，已作废**。同一台机器重测：DNS 与 TCP 443 全部正常（cdn 与 gcore 同为 Cloudflare 的 104.16.179–180.112，raw 为 185.199.108–111.133），`curl_cffi`（chrome 指纹）与 PowerShell 两种客户端访问 cdn/gcore/raw 均 200，随机抽 40 条 `image_urls` 40/40 返回 200，平均约 0.8 秒/张。

真正值得注意的是**跳转**：jsDelivr 对 gfriends 的部分图片不亲自出图，而是 301 到 raw ——

```text
GET https://cdn.jsdelivr.net/gh/gfriends/gfriends@master/Content/y-Minnano/AI-Fix-AYUMI.jpg
→ 301, Location: https://raw.githubusercontent.com/gfriends/gfriends/master/Content/y-Minnano/AI-Fix-AYUMI.jpg
```

同一时刻 `Filetree.json`（6.5 MB）、`README.md` 等文件是直出 200，那张 JPG 用 HEAD 请求也返回 200。也就是说 jsDelivr 的行为按文件而异、HEAD 与 GET 还不一致，**“jsDelivr 为主”在图片上并不成立，至少要有一部分图片最终落在 raw**。所以：客户端必须能跟随 301（不能假设 jsDelivr 一定自己缓存图片），`image_urls` 暂不需要改动。

**踩过的坑**：

1. 先按"任意尾数都剥"实现，结果 `演员0000`/`演员0010` 这种编号被剥成同一个 key，`pack()` 直接报重复 key —— 说明这条规则对真名同样有破坏性，遂收紧为"必须带分隔符"。
2. 首版数据用旧规则生成过一遍，重跑时 `merge()` 把旧名（`葵-1`）当新别名并进新记录，`validate` 报"aliases 不应包含 name 本身"。修法：`merge()` 允许"新名与 key 一致"时接管展示名、旧名退进别名，然后重建数据。

**仓库与线上校验（2027-01-01）**：仓库 `zm3788/gfriends-info` 为**公开**仓，`main` 首次推送 `23d3ba0`，78 个文件、约 19.5 MB。

`tools/verify_published.py` 按客户端方式走 HTTP 复核通过：

```text
index: 6339B schema=1 shards=48 total=32555
48 片全部校验通过: total=32555 keys=32555 raw 备用地址=200
```

即线上 48 片的 `bytes`/`sha256`/`count` 与 `index.json` 完全一致、`key` 无重复、桶归属正确 —— 也顺带证明 `.gitattributes` 的 `eol=lf` 生效（换成 CRLF 会立刻 sha256 不符）。

公开仓还有个附带好处：Actions 对公开仓库的标准 runner **不计分钟数**，恢复定时抓取时不会挤占账号额度。

### 14.1 首版之后的状态（2027-01-02，当前口径）

§14 上表与那一段校验输出是**首版**（19.2 MiB / 32,555 条 / 15 个用例）的记录，保留作历史。当前实际状态：

| 项 | 当前值（2027-01-02） |
|---|---|
| 记录数 / 分片 | 32,702 / 48（每片 611–734 条） |
| raw 总计 | 23,766,909 B ≈ 22.7 MiB（gzip 合计 2,374,122 B ≈ 2.27 MiB） |
| `stats` | `with_profile=10,449`、`with_avatar=32,555`、`with_alias=9,996` |
| `updated_at` | `2027-01-01T17:25:33Z` |
| 工作池 | 扩面池 22,253（假名部分已抓完，剩全非假名）、复核池 10,449 |
| 单测 | 38 项（`tests/` 7 个文件：actors_store / generic / new_sources / sync_behavior / minnano / work_pool） |
| 本地补档案战果 | 136 批 / 13,317 个假名 / 回滚 0 批 / 命中率 66.4% / 单批 190–255 秒 |

本地 `python -m tools.validate` 通过、`pytest` 38 项通过。**线上复核脚本本机暂不可用**：2027-01-02 实测 `raw.githubusercontent.com` 与 `cdn.jsdelivr.net` 均超时，`tools/verify_published.py` 默认走 raw 会直接超时；只有 `gcore.jsdelivr.net` 可用（1.1 秒），可钉 commit 复核：

```text
https://gcore.jsdelivr.net/gh/zm3788/gfriends-info@<commit-sha>/data/Actors/index.json
```

`tools/verify_published.py` 的历史输出（2027-01-01 06:25，`with_profile` 当时还是 510，保留作对照）：

```text
取数地址: https://raw.githubusercontent.com/zm3788/gfriends-info/main/data/Actors
index: 6341B schema=1 shards=48 total=32579
updated_at: 2027-01-01T06:25:04Z stats={'with_profile': 510, 'with_avatar': 32555, 'with_alias': 432}
48 片全部校验通过: total=32579 keys=32579
jsDelivr 参考: updated_at=2027-01-01T03:40:10Z(分支缓存会滞后,只可用于按 commit 固定的地址)
```

即线上 48 片的 `bytes`/`sha256`/`count` 与 `index.json` 完全一致、`key` 无重复；jsDelivr `@main` 当时仍停在 `03:40` 的旧版本，印证了 §3.1 的结论。

自动补档案的节奏（**2027-01-02 现状**）：

- Actions 的定时与 push 触发都已停用，`wikipedia,wikidata` 只有手动 dispatch 才会跑；
- 覆盖率这轮是靠本地 minnano 打的：136 批 × 100 个假名，每批 `validate` → commit → push，回滚 0 批；
- minnano 拿到的生日/三围在字段优先级里高于 wikipedia，将来恢复 CI 也不会被覆盖；
- 假名部分已抓完，扩面池剩下的 22,253 个 key 全是中文译名/罗马字名，minnano 查不到。

工作池从数据派生（§6.3），所以本地跑的就是「数据里还没档案的人」，不再围着 3,391 个种子名字转。

