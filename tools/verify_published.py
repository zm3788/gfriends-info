"""按客户端的方式验证线上数据: 取 index → 校验 sha256/bytes/count → 校验桶归属。"""

import hashlib
import json
from urllib.parse import quote

import httpx

BASE = "https://cdn.jsdelivr.net/gh/zm3788/gfriends-info@main/data/Actors"
RAW_BASE = "https://raw.githubusercontent.com/zm3788/gfriends-info/main/data/Actors"


def fnv1a32(text: str) -> int:
    value = 2166136261
    for byte in text.encode("utf-8"):
        value ^= byte
        value = (value * 16777619) & 0xFFFFFFFF
    return value


def main() -> None:
    with httpx.Client(timeout=60.0, follow_redirects=True) as client:
        index_raw = client.get(BASE + "/index.json").content
        index = json.loads(index_raw)
        print(f"index: {len(index_raw)}B schema={index['schema']} shards={index['shard_count']} total={index['total']}")
        total = 0
        keys = set()
        for entry in index["shards"]:
            raw = client.get(f"{BASE}/{entry['name']}").content
            digest = hashlib.sha256(raw).hexdigest()
            assert len(raw) == entry["bytes"], f"{entry['name']} bytes {len(raw)} != {entry['bytes']}"
            assert digest == entry["sha256"], f"{entry['name']} sha256 不符"
            items = json.loads(raw)["items"]
            assert len(items) == entry["count"], f"{entry['name']} count 不符"
            bucket = int(entry["name"][6:8])
            for item in items:
                assert fnv1a32(item["key"]) % index["shard_count"] == bucket
                keys.add(item["key"])
            total += len(items)
        assert total == index["total"] == index["count"], f"合计 {total} != {index['total']}"
        assert len(keys) == total, f"key 重复: {total - len(keys)}"
        raw_status = client.get(RAW_BASE + "/index.json").status_code
        print(f"48 片全部校验通过: total={total} keys={len(keys)} raw 备用地址={raw_status}")


if __name__ == "__main__":
    main()
