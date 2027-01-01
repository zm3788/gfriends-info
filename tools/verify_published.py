"""按客户端的方式验证线上数据: 取 index → 校验 sha256/bytes/count → 校验桶归属。

默认走 raw.githubusercontent —— jsDelivr 的 ``@main`` 是按文件缓存的,机器人一提交就会
出现"index 是新的、分片还是旧的",按 sha256 校验直接失败(2027-01-01 实测: jsDelivr 停在
首版数据 with_profile=0,raw 已是 68)。分片这种随时会变的内容不能走 jsDelivr,
除非把地址钉在某个 commit SHA 上。
"""

import hashlib
import json
import sys
import time

import httpx

BASE = "https://raw.githubusercontent.com/zm3788/gfriends-info/main/data/Actors"
CDN_BASE = "https://cdn.jsdelivr.net/gh/zm3788/gfriends-info@main/data/Actors"


def fnv1a32(text: str) -> int:
    value = 2166136261
    for byte in text.encode("utf-8"):
        value ^= byte
        value = (value * 16777619) & 0xFFFFFFFF
    return value


def _fetch_shard(client: httpx.Client, base: str, entry: dict) -> bytes:
    """取一片并校验;raw 的分文件缓存会让 index 与分片短暂不同步,所以允许重试几次。"""
    last = ""
    for attempt in range(3):
        raw = client.get(f"{base}/{entry['name']}").content
        digest = hashlib.sha256(raw).hexdigest()
        if len(raw) == entry["bytes"] and digest == entry["sha256"]:
            return raw
        last = f"{entry['name']} 取到 {len(raw)}B/{digest[:12]},期望 {entry['bytes']}B/{entry['sha256'][:12]}"
        if attempt < 2:
            print(f"  {last} —— 疑似缓存过渡,5 秒后重试")
            time.sleep(5)
    raise AssertionError(last)


def main() -> None:
    base = CDN_BASE if "--cdn" in sys.argv else BASE
    print(f"取数地址: {base}")
    with httpx.Client(timeout=60.0, follow_redirects=True) as client:
        index_raw = client.get(base + "/index.json").content
        index = json.loads(index_raw)
        print(f"index: {len(index_raw)}B schema={index['schema']} shards={index['shard_count']} total={index['total']}")
        print(f"updated_at: {index['updated_at']} stats={index['stats']}")
        total = 0
        keys = set()
        for entry in index["shards"]:
            raw = _fetch_shard(client, base, entry)
            items = json.loads(raw)["items"]
            assert len(items) == entry["count"], f"{entry['name']} count 不符"
            bucket = int(entry["name"][6:8])
            for item in items:
                assert fnv1a32(item["key"]) % index["shard_count"] == bucket
                keys.add(item["key"])
            total += len(items)
        assert total == index["total"] == index["count"], f"合计 {total} != {index['total']}"
        assert len(keys) == total, f"key 重复: {total - len(keys)}"
        print(f"{len(index['shards'])} 片全部校验通过: total={total} keys={len(keys)}")
        if base != CDN_BASE:
            try:
                cdn = json.loads(client.get(CDN_BASE + "/index.json").content)
                print(f"jsDelivr 参考: updated_at={cdn['updated_at']}(分支缓存会滞后,只可用于按 commit 固定的地址)")
            except httpx.HTTPError as exc:
                print(f"jsDelivr 参考: 取不到({exc})")


if __name__ == "__main__":
    main()
