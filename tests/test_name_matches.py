"""``name_matches`` 的匹配口径: 包含规则 + javdatabase 专用的拉丁词序无关规则。

2027-01-02 实测: javdatabase 写"名 姓"(``Yua Mikami`` ← slug ``yua-mikami``),
而 gfriends 的文件名是"姓 名"(``Akane Haruna``)。"互相包含"两边都不成立,
30 个双词罗马字名只中 1 个,而唯一中的是单词名 ``Ami``。
"""

from __future__ import annotations

from scraper.sources.base import name_matches
from scraper.sources.javdatabase import _pick

LABEL = "Haruna Akane"  # 站上的写法: 名在前


def test_default_still_requires_containment():
    assert name_matches(LABEL, "Akane Haruna") is None


def test_latin_order_free_matches_reversed_two_token_name():
    assert name_matches(LABEL, "Akane Haruna", latin_order_free=True) == "Akane Haruna"


def test_latin_order_free_ignores_case_and_accents():
    assert name_matches("Shoko Akase", "Akase Shôko", latin_order_free=True) == "Akase Shôko"
    assert name_matches("YUA MIKAMI", "yua mikami", latin_order_free=True) == "yua mikami"


def test_latin_order_free_needs_the_same_tokens():
    assert name_matches("Akane Haruna", "Akane Haruko", latin_order_free=True) is None
    assert name_matches("Yua Mikami Ai", "Yua Mikami Yo", latin_order_free=True) is None


def test_latin_order_free_does_not_loosen_cjk():
    # 汉字名不走这条规则: 三上悠亜 与 悠亜三上 在日文里是不同的写法,不能靠集合相等认人
    assert name_matches("三上悠亜", "悠亜三上", latin_order_free=True) is None
    assert name_matches("三上悠亜", "三上悠亜", latin_order_free=True) == "三上悠亜"


def test_hints_still_win_with_order_free():
    assert name_matches(LABEL, "Nope Nope", ("Haruna Akane",), latin_order_free=True) == "Haruna Akane"


def test_pick_prefers_main_name_over_alias():
    html = (
        '<a href="https://www.javdatabase.com/idols/haruna-akane/">Haruna Akane</a>'
    )
    assert _pick(html, "Akane Haruna") == "https://www.javdatabase.com/idols/haruna-akane/"


def test_pick_ignores_unrelated_names():
    html = (
        '<a href="https://www.javdatabase.com/idols/akane-mai/">Mai Akane</a>'
        '<a href="https://www.javdatabase.com/idols/?_sort_=most_favorited">Most Favorited</a>'
    )
    assert _pick(html, "Akane Haruna") is None
