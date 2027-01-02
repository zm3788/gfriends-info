"""gfriends 头像地址的口径: ``image_urls`` 一律 raw GitHub,不是 jsDelivr。

以前反过来(jsDelivr 主、raw 只在 ``source_urls``),2027-01-02 改成 raw 主。这里把口径钉住,
免得以后有人按"CDN 更快"又改回去 —— jsDelivr 按文件缓存分支内容、部分图片还会 301 回 raw。
"""

from scraper.sources.gfriends import CONTENT_RAW, REPO_BLOB, records_from_filetree


def _filetree() -> dict:
    return {
        "Content": {
            "y-Minnano": {"三上悠亜-131.jpg": "AI-Fix-SANJOU-YUA.jpg?t=20270101"},
            "a-Minnano": {"三上悠亜.jpg": "AI-Fix-SANJOU-YUA-2.jpg?t=20270101"},
        },
        "Information": {"Timestamp": "20270101"},
    }


def test_image_urls_use_raw_github():
    records = records_from_filetree(_filetree())
    assert len(records) == 1
    record = records[0]
    assert record["image_urls"], "头像不能为空"
    for url in record["image_urls"]:
        assert url.startswith(CONTENT_RAW + "/"), url
        assert "jsdelivr" not in url, url
        assert "?t=" not in url, "缓存时间戳不该进地址"


def test_image_urls_keep_source_page_not_image():
    record = records_from_filetree(_filetree())[0]
    # source_urls 存的是仓库页面(能点开看),不是图片直链
    assert record["source_urls"]["gfriends"].startswith(REPO_BLOB + "/")


def test_image_urls_dedup_and_cap():
    # 同一个演员出现在 6 个文件夹 = 6 张头像,只留前 4 张
    content = {f"folder{i}": {"三上悠亜.jpg": f"AI-Fix-ACTOR-{i}.jpg"} for i in range(6)}
    record = records_from_filetree({"Content": content})[0]
    assert len(record["image_urls"]) == 4  # MAX_IMAGES
    assert len(set(record["image_urls"])) == 4
