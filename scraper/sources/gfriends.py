"""gfriends 头像索引 (L1): 只读 ``Filetree.json``,不下载任何图片。

``Filetree.json`` 结构: ``{"Content": {文件夹: {目标文件名: 实际文件名?t=时间戳}}, "Information": {...}}``。
文件夹 51 个(按假名/字母分组的厂牌与来源),叶子约 10.7 万个,唯一目标名约 3.4 万个。

一个目标名可能出现在多个文件夹: 视作同一演员的多张头像,``image_urls`` 保留多张,第一张为主。
``image_urls`` 用 raw GitHub 地址(2027-01-02 起;此前用 jsDelivr,见 ``docs/data-service-log.md``),
仓库页面地址写进 ``source_urls``。
"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote

from scraper.models import base_name, key_of, make_record, merge, normalize_name, now_utc
from scraper.sources.base import SourceError, get_text, make_client

FILE_TREE_URLS = (
    "https://cdn.jsdelivr.net/gh/gfriends/gfriends@master/Filetree.json",
    "https://raw.githubusercontent.com/gfriends/gfriends/master/Filetree.json",
)
#: 头像主地址: raw GitHub。jsDelivr 不是主地址 —— 它按文件缓存分支内容、部分图片还会 301 回 raw,
#: 同一批地址里行为不一致(见 ``docs/data-service-log.md`` 2027-01-02)。需要 CDN 的客户端把
#: ``raw.githubusercontent.com/gfriends/gfriends/master/Content`` 换成
#: ``cdn.jsdelivr.net/gh/gfriends/gfriends@master/Content`` 即可,记录里一律写 raw。
CONTENT_RAW = "https://raw.githubusercontent.com/gfriends/gfriends/master/Content"
REPO_BLOB = "https://github.com/gfriends/gfriends/blob/master/Content"
#: 单个演员最多留几张头像,避免一条记录塞进十几张图把分片撑大
MAX_IMAGES = 4
#: 名字长度下限(去空白后),过短的多是噪声或占位
MIN_NAME_LEN = 2


def _quote_path(*parts: str) -> str:
    return "/".join(quote(part, safe="!~*'()-_.$&+,;=:@") for part in parts)


def _image_urls(folder: str, filename: str) -> tuple[str, str]:
    """返回 (raw 图片地址, 仓库页面地址);文件名里的 ``?t=`` 是缓存时间戳,不参与路径。"""
    clean = filename.split("?", 1)[0]
    path = _quote_path(folder, clean)
    return f"{CONTENT_RAW}/{path}", f"{REPO_BLOB}/{path}"


async def fetch_filetree(verbose: bool = False) -> dict[str, Any]:
    async with make_client(timeout=120.0) as client:
        last: Exception | None = None
        for url in FILE_TREE_URLS:
            try:
                text = await get_text(client, url)
                data = json.loads(text)
            except (SourceError, ValueError) as exc:
                last = exc
                if verbose:
                    print(f"  Filetree 取不到,换下一个地址: {exc}")
                continue
            if not isinstance(data, dict) or not isinstance(data.get("Content"), dict):
                last = SourceError(f"{url} 返回结构不对")
                continue
            if verbose:
                print(f"  Filetree 来自 {url}")
            return data
        raise SourceError(f"Filetree 全部地址失败: {last}")


def records_from_filetree(data: dict[str, Any], verbose: bool = False) -> list[dict[str, Any]]:
    """把 Filetree 摊平成演员记录: 按基本名归并,头像与别名取并集。"""
    content = data.get("Content") or {}
    grouped: dict[str, list[tuple[str, str, str]]] = {}
    total = 0
    skipped = 0
    for folder, sub in content.items():
        if not isinstance(sub, dict):
            continue
        for target, value in sub.items():
            if not isinstance(value, str):
                continue
            total += 1
            stem = target.rsplit(".", 1)[0] if "." in target else target
            name = normalize_name(stem)
            if len(name.replace(" ", "")) < MIN_NAME_LEN:
                skipped += 1
                continue
            grouped.setdefault(key_of(name), []).append((folder, value, name))

    records: list[dict[str, Any]] = []
    for key, entries in grouped.items():
        variants = [name for _, _, name in entries]
        # 展示名取"去掉编号后缀后"的最短写法: 只有 `-1` 变体的演员不会把编号显示成名字
        display = min(variants, key=lambda value: (len(base_name(value)), len(value), value))
        display = base_name(display)
        aliases = sorted({base_name(variant) for variant in variants if base_name(variant) != display})
        images: list[str] = []
        sources: list[str] = []
        provider = ""
        for folder, value, _ in entries:
            image, blob = _image_urls(folder, value)
            if image not in images:
                images.append(image)
            if not provider:
                provider = f"{folder}/{value.split('?', 1)[0]}"
                sources.append(blob)
            if len(images) >= MAX_IMAGES:
                break
        record = make_record(
            display,
            "gfriends",
            aliases=aliases,
            image_urls=images,
            provider_id=provider,
            source_url=sources[0] if sources else None,
        )
        records.append(record)

    if verbose:
        print(f"  Filetree 叶子 {total} 个,跳过 {skipped} 个,归并出 {len(records)} 条记录")
    return records


def filetree_stamp(data: dict[str, Any]) -> str:
    """Filetree 自带的时间戳,用作状态文件的"索引版本"。"""
    info = data.get("Information") or {}
    stamp = info.get("Timestamp")
    return f"{stamp}" if stamp else now_utc()


def merge_into(existing: dict[str, dict[str, Any]], fresh: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int, int]:
    """把本轮 L1 结果并进已有记录: 返回 (全量记录, 新增数, 更新数)。

    gfriends 是头像与别名的主要来源,不删除已有档案字段;别名/头像只做并集。
    """
    created = updated = 0
    for record in fresh:
        old = existing.get(record["key"])
        if old is None:
            existing[record["key"]] = record
            created += 1
            continue
        merged = merge(old, record)
        if merged != old:
            existing[record["key"]] = merged
            updated += 1
    return list(existing.values()), created, updated
