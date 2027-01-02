"""脏值过滤: 写入端就按 validate 的口径清洗字段。

起因是 CI 上真实炸过一轮 —— 站点返回 ``birthday=1901-00-00``(日月为 0)和 ``0055-00-00``,
``tools/validate.py`` 判非法,整个 run 失败,那一轮抓到的数据一条没落盘。校验端已经把
口径集中在 ``scraper/models.py``,这里验证写入端同一套规则会先把脏值丢掉。
"""

from __future__ import annotations

import pytest

from scraper.models import clean_field, make_record
from tools.validate import validate_item


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("1901-00-00", None),  # 只有年份,日月为 0: 真实炸过 CI 的那种
        ("0055-00-00", None),
        ("1990-13-01", None),
        ("1990-02-30", None),
        ("1990-05-06", "1990-05-06"),
        ("1990-5-6", "1990-05-06"),  # 不补零也认
        ("", None),
        (19900506, None),  # 不是字符串就不猜
    ],
)
def test_birthday_only_keeps_real_dates(value, expected):
    assert clean_field("birthday", value) == expected


@pytest.mark.parametrize(
    ("field", "value", "expected"),
    [
        ("height", 160, 160),
        ("height", "160", 160),
        ("height", "160cm", 160),
        ("height", 160.0, 160),
        ("height", 300, None),
        ("height", True, None),  # bool 不是数值
        ("height", "一百六", None),
        ("bust", 85, 85),
        ("waist", 20, None),
        ("hip", 90, 90),
        ("cup", "f", "F"),
        ("cup", "F", "F"),
        ("cup", "Z", None),
        ("gender", "Female", "female"),
        ("gender", "x", None),
        ("birthplace", "東京都", "東京都"),  # 其余字段原样保留
    ],
)
def test_field_values_follow_validate_rules(field, value, expected):
    assert clean_field(field, value) == expected


def test_make_record_drops_dirty_values_and_reports_them():
    dropped: list[str] = []
    record = make_record(
        "测试 一花",
        "wikipedia",
        fields={"birthday": "1901-00-00", "height": 300, "waist": 58, "cup": "Z"},
        dropped=dropped,
    )

    assert "birthday" not in record
    assert "height" not in record
    assert "cup" not in record
    assert record["waist"] == 58
    # 来源标注也跟着少: 被丢掉的字段不该留在 field_sources 里
    assert "birthday" not in record["field_sources"]
    assert sorted(dropped) == ["birthday='1901-00-00'", "cup='Z'", "height=300"]


def test_make_record_output_passes_item_validation():
    """写入端与校验端同源: make_record 出来的记录不该再被 validate 判错。"""
    record = make_record(
        "测试 二花",
        "wikipedia",
        fields={
            "birthday": "1992-3-4",
            "height": "158cm",
            "bust": 88,
            "cup": "e",
            "gender": "Female",
            "birthplace": "大阪府",
        },
        image_urls=["https://example.com/a.jpg"],
    )
    errors: list[str] = []
    validate_item(record, errors)
    assert errors == []
    assert record["birthday"] == "1992-03-04"
    assert record["height"] == 158
    assert record["cup"] == "E"
    assert record["gender"] == "female"
