"""探针的取链与标签提取: 别把"排序入口"当成演员详情页,也别只试第一个链接。

2027-01-02 的真实翻车: javdatabase 在 CI 里可达、搜索页有 20–25 个 `/idols/` 链接,
但探针只打开第一个,而第一个是 `/idols/?_sort_=most_favorited`(按收藏排序的索引页),
于是抽出 0 个字段 —— 差点据此判定"这站抽不到三围"。
"""

from __future__ import annotations

from scraper.probe import CANDIDATES, links_with_labels

JAVDB_PATTERN = next(c for c in CANDIDATES if c.name == "javdatabase").detail
SEARCH_HTML = """
<div class="results">
  <a href="https://www.javdatabase.com/idols/?_sort_=most_favorited">Most Favorited</a>
  <a href="https://www.javdatabase.com/idols/yua-mikami/" class="loop"><span>Yua</span> Mikami</a>
  <a href="https://www.javdatabase.com/idols/mikami-yua/">Mikami Yua</a>
</div>
"""


def test_sort_entry_is_not_an_idol_link():
    urls = [url for url, _ in links_with_labels(SEARCH_HTML, JAVDB_PATTERN)]
    assert not any("_sort_" in url for url in urls)
    assert urls == [
        "https://www.javdatabase.com/idols/yua-mikami/",
        "https://www.javdatabase.com/idols/mikami-yua/",
    ]


def test_labels_are_extracted_without_tags():
    labels = dict(links_with_labels(SEARCH_HTML, JAVDB_PATTERN))
    assert labels["https://www.javdatabase.com/idols/yua-mikami/"] == "Yua Mikami"
    assert labels["https://www.javdatabase.com/idols/mikami-yua/"] == "Mikami Yua"


def test_duplicate_links_collapse():
    html = JAVDB_PATTERN and SEARCH_HTML + SEARCH_HTML
    assert len(links_with_labels(html, JAVDB_PATTERN)) == 2
