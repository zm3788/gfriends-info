# 演员数据仓库格式（schema 2）

本目录是**已发布的数据本体**，由 `scraper/cli.py` 生成，`tools/actors_store.py` 读写。手工改这个目录里的文件没有意义 —— 下一轮同步会覆盖，且会破坏 `sha256`。

## 1. 目录

```text
data/Actors/
├─ index.json          # 清单：schema、分片数、条数、每片 bytes/sha256，最后写
└─ shard-00.json …     # 分片，每片只有 {"items": [...]}，items 按 key 排序
```

片数由 `index.json` 的 `shard_count` 决定（当前 48）。**客户端不要写死片数**，按清单来。

## 2. 分桶

```text
bucket = FNV-1a32(key 的 UTF-8 字节) % shard_count
```

- 偏移基数 `2166136261`，质数 `16777619`，每步 `mod 2^32`。
- 片名 `shard-{bucket:02d}.json`。
- 参考实现（Python）：

```python
def fnv1a32(text: str) -> int:
    value = 2166136261
    for byte in text.encode("utf-8"):
        value ^= byte
        value = (value * 16777619) & 0xFFFFFFFF
    return value
```

- 参考实现（JS）：

```js
function fnv1a32(text) {
  let h = 2166136261;
  for (const b of new TextEncoder().encode(text)) {
    h ^= b;
    h = Math.imul(h, 16777619) >>> 0;
  }
  return h >>> 0;
}
```

`key` 是记录里的 `key` 字段（稳定身份键），不是 `name`。

## 3. 分片结构

```json
{"items":[{"key":"三上悠亜","name":"三上悠亜","image_urls":["https://…"],"updated_at":"2027-01-01T00:00:00Z"}]}
```

片里**只有 `items`**。任何汇总信息都在 `index.json`，不要指望从片里读到 `total`。

## 4. 清单结构

```json
{
  "schema": 2,
  "algorithm": "fnv1a32-mod",
  "shard_count": 48,
  "updated_at": "2027-01-02T11:43:21Z",
  "total": 32702,
  "count": 32702,
  "stats": {"with_profile": 10601, "with_avatar": 32555, "with_alias": 9855},
  "shards_written": 0,
  "shards": [{"name": "shard-00.json", "count": 710, "bytes": 457285, "sha256": "…"}]
}
```

（上面是 2027-01-02 的实测值：32,702 条、单片 611–734 条 / 433–532 KiB、全部 48 片合计 24,232,825 B ≈ 23.1 MiB、gzip 约 2.3 MiB；`index.json` 本身 6,382 B。数值会随每轮同步变化，客户端只按字段读，不要抄这些常量。）

- `total` 与 `count` 恒等，且必须等于所有片 `count` 之和。
- `updated_at` 是 UTC ISO 秒级时间；没有片变化的一轮沿用上一次的值，所以“时间没变”就等于“数据没变”。记录级的 `updated_at` 同理（见 `README.md` §5.2）。
- `shards_written` 是本轮真正落盘的片数（内容没变的片不重写，可以为 0）。上面示例写 0，真实值看当前 `index.json` —— 它是每轮的量，不适合写进文档当常量。
- `shards` 顺序按 bucket 递增，`len(shards) == shard_count`。

## 5. 记录字段

| 字段 | 类型 | 说明 |
|---|---|---|
| `key` | string | 稳定键，分桶用；生成后不再改 |
| `name` | string | 展示名，可修正 |
| `aliases` | string[] | 别名，不含 `name` |
| `gender` | string | `female` / `male` / `unknown`，未知时不写 |
| `birthday` | string | `YYYY-MM-DD` |
| `birthplace` | string | 出生地 |
| `height` / `bust` / `waist` / `hip` | number | cm |
| `cup` | string | `A`–`K` |
| `overview` | string | 简介 |
| `tagline` | string | 短句 |
| `image_urls` | string[] | 头像 URL（不存图片二进制），第一张为主 |
| `provider_ids` | object | 站点 → 站点内 ID |
| `source_urls` | object | 站点 → 页面地址 |
| `field_sources` | object | 字段 → 实际来源站点 |
| `updated_at` | string | UTC ISO 秒级 |

约束：

- **空字段省略，不写 `null`、不写空串。**
- `aliases` 取并集，不因某次抓取失败而删除；`name` 改名只改 `name`，`key` 不动。
- `field_sources` 的站点名只允许 `gfriends / minnano / javdb / javdatabase / javbus / wikidata / wikipedia / theporndb / avbase`（与 `tools/validate.py` 的 `SOURCES` 白名单一致）。
- `field_sources` 的字段名只允许记录里真实存在的字段；某个字段没写来源就不写这个键。
- 不发布 raw 页面快照、cookie、图片二进制。

## 6. 写入顺序与原子性

1. 逐片写（同目录临时文件 → 原子改名）。
2. 片数变少时删除多余旧片。
3. **最后写 `index.json`** —— 它是整轮更新的提交点。

读取方只要发现 `index.json` 的 `sha256` 对不上某片，就说明抓到了半轮数据，应丢弃重取。

## 7. 读取校验（客户端照做）

1. `schema == 2`、`algorithm == "fnv1a32-mod"`。
2. `len(shards) == shard_count`。
3. 逐片：字节数 == `bytes`，`sha256` 相符，`len(items) == count`。
4. 合计条数 == `total`，`key` 跨片唯一，且 `fnv1a32(key) % shard_count` 落在该片。

四项任一不过，整份数据视为不可用。

## 8. 与 `data/seed/` 的关系

`data/seed/` 里的名单只是**建库初期的种子**，不参与发布；发布数据只由 `data/Actors/` 表达。

抓取队列现在由 `data/Actors/` 自己派生（`scraper/aggregate.py` 的 `work_pool()`）：
扩面池 = 本目录里任一档案字段都为空的 key，复核池 = 已有档案的 key（`next_due` 30 天）。
所以**想看还差多少人、下一轮会抓谁，看这里就够了**，不用去翻 seed 名单。

数据是谁写的：Actions 每 6 小时自动跑一轮 `wikipedia,wikidata` 并提交，也可手动 dispatch（改抓取代码时 `push` 触发跑 30 个名字）；`minnano` 只能在本机跑
（`python -m scraper.cli l2 --sites minnano --kana-only --limit N`，默认 `--pool data`），跑完同样落到这里再提交。
两条路都经 `tools/actors_store.pack()` 写盘，所以格式完全一致。

## 9. 取数地址

仓库公开，无需 token：

```text
# 首选
https://raw.githubusercontent.com/zm3788/gfriends-info/main/data/Actors/index.json
https://raw.githubusercontent.com/zm3788/gfriends-info/main/data/Actors/shard-XX.json
```

**不要用 jsDelivr 的 `@main` 取这些文件。** 它的分支缓存是按文件记的，机器人一提交就会出现
`index.json` 是新的、分片还是旧的，按 `sha256` 校验必然失败（2027-01-01 实测：raw 上 `with_profile`
已到 510、`updated_at=06:25`，jsDelivr `@main` 还停在 `03:40` 那版）。一定要走 jsDelivr 就钉在某个 commit 上：

```text
https://cdn.jsdelivr.net/gh/zm3788/gfriends-info@<commit-sha>/data/Actors/index.json
```

缓存过渡期的正确做法：`sha256` 对不上就等 5–10 秒重挤一次，或换到另一个源；连续多次（超过 10 分钟）
都对不上才当成数据问题。raw 本身也有几分钟的边缘缓存，所以同一轮里要把 `index.json` 和各片当成
同一份快照来看 —— 校验通过才算拿到一致快照，不然重试。仓库自带的复核脚本：
`python tools/verify_published.py`（默认走 raw，加 `--cdn` 才走 jsDelivr）。
