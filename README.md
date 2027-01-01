# gfriends-info

独立的演员资料数据服务：自动抓取、聚合、发布演员资料 JSON，并提供只读查询接口。

- 状态：已发布首版数据（L1 索引 32,555 条 / 48 片 / 19.2 MiB）；L2 档案抓取器已写但未实测
- 待办：见 [TODO.md](TODO.md)（一期静态数据 / 二期只读 API / 三期演员写真元数据）
- 建立日期：2027-01-01
- 目标仓库：`zm3788/gfriends-info`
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
├─ data/
│  ├─ Actors/
│  │  ├─ index.json              # 清单，最后写
│  │  ├─ shard-00.json ... shard-47.json
│  │  └─ README.md               # 数据格式规范
│  ├─ seed/
│  │  ├─ priority.txt            # 优先补档案的演员名
│  │  └─ extra.txt               # 手动补充的演员名
│  └─ search/
│     └─ alias-00.json ...       # 别名/前缀索引（API 阶段）
├─ state/
│  ├─ actors.json                # 每个演员的抓取状态
│  ├─ sites.json                 # 站点熔断状态
│  └─ heartbeat.json             # 防 60 天无提交停用
├─ scraper/
│  ├─ sources/                   # 各站点适配器
│  ├─ aggregate.py               # 多来源合并
│  ├─ models.py                  # 数据模型
│  └─ cli.py                     # 抓取入口
├─ tools/
│  ├─ actors_store.py            # bucket / pack / unpack / check
│  └─ validate.py                # 结构和字段校验
├─ worker/
│  └─ src/                       # Cloudflare Worker（API 阶段）
├─ tests/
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

| 字段 | 优先来源 |
|---|---|
| 生日、身高、三围、罩杯 | Minnano > JavDB > Wikipedia > ThePornDB > Avbase |
| 简介 | Wikipedia > ThePornDB > JavDB > Avbase |
| 别名 | 所有来源取并集 |
| 头像 | GFriends > ThePornDB > JavDB > Avbase |

已有字段来自更高优先级来源时不覆盖；同优先级来源可以更新值；新来源优先级更高才替换。

## 6. 数据来源与抓取策略

### 6.1 两层数据

| 层 | 内容 | 规模 | 更新方式 |
|---|---|---|---|
| L1 索引层 | 名字、别名、头像 URL、gfriends ID | 10.8 万头像条目；约 3–4 万唯一名字；归并后约 2.9 万候选演员 | 每天扫 gfriends Filetree |
| L2 档案层 | 生日、身高、三围、出生地、简介 | 先做重点名单 | 每 6 小时抓一批 |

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

按 2027-01-01 的 `Filetree.json` 实测：

| 口径 | 数量 |
|---|---|
| 头像条目 / 叶子文件 | 107,768 |
| 唯一目标头像名 | 39,399 |
| 去掉 `AI-Fix-` 前缀和 `-数字` 后缀后的候选演员 | 28,926 |

因此“10 万多个演员”不准确：10 万多是头像条目。按头像目标归并后，候选演员约 2.9 万个；这个数字仍可能因同名不同人、别名未归并而有偏差。

数据会随 Gfriends Bot 更新变化，以上只是当前快照。

数据源：`https://github.com/gfriends/gfriends/blob/master/Filetree.json`。

### 6.3 档案补全名单

第一版不做全部候选演员的档案，先抓重点。

首批名单已经生成：`data/seed/priority.txt`

- 来源：AllMovies 12 个分片的演员字段
- 源条目：17,486 条
- 原始演员字符串：19,176 条
- 清洗后唯一名字：3,391 个
- 过滤噪声片段：153 条
- 排序：出现次数降序，其次按名字排序

生成脚本：`tools/seed_from_allmovies.py`；元数据：`data/seed/meta.json`；规则说明：`data/seed/README.md`。

后续补充：

1. `data/seed/extra.txt`：手动补充的演员。
2. API 阶段可以增加“请求队列”，由外部提交需要补全的名字。
3. 可选：按 gfriends 图片数量、名字完整度排序，优先抓资料较全的演员。

这样第一版能在较短时间内产出可用数据，而不是等几个月才看到结果。

### 6.4 站点适配器

独立实现，不依赖任何客户端：

- `gfriends`：头像、别名、gfriends ID
- `minnano`：生日、身高、三围、罩杯、出生地
- `javdb`：档案、别名、头像、JavDB ID
- `javdatabase`：生日、身高、三围、英文/别名（罗马字 slug）
- `javbus`：档案、生日、身高、三围
- `wikidata`：生日、身高、多语言别名（必须是 `P31=Q5` 且名字对得上）
- `wikipedia`：简介、生日、出生地
- `theporndb`：档案、头像（后续）
- `avbase`：档案（后续）

当前默认只开 `wikipedia, wikidata`（见 `scraper/cli.py` 的 `DEFAULT_SITES`），其余站点代码保留、需要时用 `--sites` 手动指定。2027-01-01 在 GitHub Actions 上实测（`state/last_run.json` 可查，`scraper/probe.py` 可复现）：

| 站点 | CI 可达性 | 结论 |
| --- | --- | --- |
| `gfriends` | 通（raw / jsDelivr） | 主力，32,555 条头像与别名 |
| `wikipedia` | 通（zh + ja MediaWiki API） | 主力档案来源，30 个名字里 27–29 个有简介与生日，约 1.5 秒/人 |
| `wikidata` | 通（`wbsearchentities` + `wbgetentities`） | 30/30 命中，生日、身高、多语别名，秒级 |
| `javdatabase` | 通（搜索页 20 个 `/idols/` 链接） | 能抓，但站点用罗马字 slug，中文名匹配经常失败，实测 30 个名字 0 命中；故不放进默认站点 |
| `minnano` | 本地通（浏览器指纹），CI 403 | 普通 `httpx`/`curl` 在本机会被掐断 TLS 握手（`WinError 10054` / `curl: (35)`），同一台机器用浏览器却能打开——拦的是 TLS 指纹而非 IP。改用 `curl_cffi` 的 `impersonate="chrome"`（`scraper/sources/browser.py`）后首页、搜索页、演员页全部 200，实测 60 个假名里 21 个命中、补出 63 条档案。CI 侧仍按数据中心 IP 拦，故默认不在 CI 跑，只在本地 `--sites minnano --kana-only` |
| `javdb` | 能连，但 0 条 | 返回 200 却是 Cloudflare 验证页或结构变化，检索不到 `/actors/` 链接；同样保留待手动复核 |
| `javbus` | 首页能过年龄 cookie，搜索 0 条 | `/searchstar/<名字>` 一律 404（GET/POST 都试过），适配器留着待复核 |
| `avbase` | SPA | Next.js 前端渲染，服务端拿不到 `/actress/` 链接 |
| `av-wiki` | 通但是作品站 | `wp-json` 能搜到条目，内容都是单部作品页，不是演员档案源 |
| `jav321` / `dmm` | 502 / 年龄验证页 | 不可用 |
| `avdbs` | 通（韩文站） | 未做适配；若后续要接，需按韩文名检索 |

除上述站点，线上没有找到其他可用且合规的公开演员档案源；再扩只能走自建缓存或购买数据。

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
2. 安装 Python 依赖。
3. 同步 gfriends Filetree，更新 L1 索引。
4. 按优先级选一批演员，抓 L2 档案。
5. 合并新旧记录，保持字段来源优先级。
6. `tools/actors_store.py pack` 写分片。
7. `tools/validate.py` 校验。
8. 有变化才 commit；push 用 `git push origin HEAD:main`，冲突时 `git fetch origin main` 后 rebase 到该分支重试，三轮仍失败才放弃本轮。
9. 更新 `state/heartbeat.json`。
10. 输出任务摘要：索引数、补全数、更新数、跳过数、各站成功/失败。

触发：

- `schedule: '0 */6 * * *'`，每 6 小时。
- `workflow_dispatch`，可手动指定 `limit`、`sites`、`dry_run`。
- `concurrency: actor-sync`，不取消正在跑的任务。
- `timeout-minutes: 45`。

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

| Secret | 用途 |
|---|---|
| `JAVDB_COOKIE` | JavDB 需要时注入 |
| `THEPORNDB_API_KEY` | ThePornDB API（后续） |
| `PROXY_URL` | 站点需要代理时使用 |
| 其他站点 cookie | 按需注入 |

本仓库提交使用 `GITHUB_TOKEN`，权限 `contents: write`。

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

按 2027-01-01 的 gfriends Filetree 实测，使用紧凑 JSON、48 分片、不存 `raw` 和图片二进制估算：

| 场景 | 记录数 | 总计 raw | 48 片每片 | 总 gzip |
|---|---:|---:|---:|---:|
| 仅 L1 头像/别名索引 | 34,146 | 20.3 MB / 19.3 MiB | 369–445 KiB | 约 1.2 MiB |
| L1 + 首批 3,391 档案 | 34,814 | 22.6 MB / 21.6 MiB | 414–495 KiB | 约 1.3 MiB |
| L1 + 全部候选演员档案（上限） | 34,814 | 42.9 MB / 40.9 MiB | 784–931 KiB | 约 1.5 MiB |

说明：

- 记录数按“每个唯一 gfriends 文件名一条”估算，3.4 万条；如果先合并别名再入库，条数会降到约 2.9 万，但每条更长，总大小不会线性下降。
- 首批档案按 3,391 个名字估算，其中 2,723 个能直接匹配 gfriends，668 个是新增记录。
- 全部档案是上限估算，使用固定示例字段和约 100 字简介；实际简介长度、别名数量、多图数量会让结果上下浮动约 15%。
- `index.json` 约 6.5 KB（48 片），可忽略。
- 48 片时当前单片约 0.45 MiB，全部档案约 0.85 MiB，均低于 GitHub 单文件限制；若以后想压到 500 KiB/片以内，用 96 片；再细分到 200 KiB 需要 200 片以上，收益已很小。
- 不存图片二进制，仓库不会变成 10 GB；但每次更新会改写分片，Git 历史会慢慢增长，后续可按年做数据快照或迁移到 R2。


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
- 实跑产出 32,555 条记录，全部带头像，328 条带别名。

### 阶段 3：L2 档案抓取（wikipedia 已实测打通）

- `scraper/sources/minnano.py`、`javdb.py`、`wikipedia.py` 三个适配器。
- 2027-01-01 在 GitHub Actions 上跑通 `wikipedia`：两轮各 20 个名字，19 有简介与生日、1 个查无此人，约 1.5 秒/人；
  字段带 `field_sources` 归属，`with_profile` 从 0 涨到 38。
- `minnano` 在 CI 侧一律 403（数据中心 IP）；本地用浏览器指纹会话可正常抓（见 §6.4），所以它走本地补档案、不进 CI 默认站点。
- 修掉三个一开始就带着的问题：适配器把网络错误 `except` 掉、`--limit` 先截名单再筛到期（导致固定前 N 人反复跑、后面 3,371 个永远轮不到）、每站每次抓取新建限速器（等于不限速）。

### 阶段 4：工作流（已跑通）

- `.github/workflows/actor-sync.yml`：每 6 小时 + 手动 dispatch + 代码路径 push，单测 → 同步 → 校验 → 心跳 → 有变化才提交。
- 排程默认 `--limit 400`（约 10 分钟，3391 个名字约 9 轮覆盖完），push 触发走 30 个名字的小批量。
- `state/actors.json`（每人抓取状态与 30 天复议）、`state/sites.json`（连续 3 次失败才熔断）、`state/heartbeat.json`（闲置 30 天才写）。
- `state/last_run.json`：每轮结果与站点健康度。Actions 的运行日志需要授权才能下载，所以诊断信息跟着数据一起提交，raw 上可直接看。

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

- GitHub Actions 访问 Minnano / JavDB / Wikipedia 的稳定性未实测；先小批量跑一周。
- 公开仓有 60 天定时停用规则；心跳必须保留。
- gfriends 全部候选演员的全量档案抓取成本很高，第一版只做索引 + 重点档案。
- 演员名有歧义时跳过，不硬匹配；靠 `provider_ids` 和别名提高命中率。
- 云端数据会过期；30 天刷新，失败保留旧记录，不删除。
- 站点反爬、验证码、地区限制都可能失败；按站点熔断，不影响其他来源。
- 数据公开时注意来源站点条款和署名要求；不发布 `raw` 页面和 cookie。
- API 阶段如果流量大，GitHub raw 可能限流；需要 CDN/边缘缓存或迁移到 R2。

## 12. 已拍板与待拍板

### 已拍板

1. 项目分三期：一期静态数据与档案抓取，二期只读 API，三期演员写真元数据；API 不在一期做。

### 待拍板

1. 仓库公开还是私有。若要做公开数据服务，建议数据公开、secrets 只放 Actions；若不想公开，API 需要服务端 token。
2. L2 首批名单已按 AllMovies 生成（3,391 个）；是否还要按 gfriends 图片数量/名字完整度调整顺序。
3. 第一版站点是否只开 `gfriends + minnano + javdb + wikipedia`。建议是。
4. 仓库名是否就用 `zm3788/gfriends-info`。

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

**头像 URL**：jsDelivr（`cdn.jsdelivr.net/gh/gfriends/gfriends@master/Content/...`）为主，raw GitHub 写进 `source_urls` 作备用。本机实测 jsDelivr 可取（HEAD 200），raw 在同一网络下超时，所以顺序不能反。每人最多留 4 张。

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

公开仓还有个附带好处：Actions 对公开仓库的标准 runner **不计分钟数**，这个仓库 6 小时一轮的抓取不会再挤占账号额度。

