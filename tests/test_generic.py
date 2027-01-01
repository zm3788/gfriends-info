"""通用抽取器的行为: 能抽到常见日式标签,也必须挡住离谱的数值。"""

from __future__ import annotations

from scraper.sources.generic import extract_profile, to_text

SAMPLE = """
<table class="profile">
  <tr><th>生年月日</th><td>1993年8月16日</td></tr>
  <tr><th>身長</th><td>159cm</td></tr>
  <tr><th>スリーサイズ</th><td>B88(C) W58 H86</td></tr>
  <tr><th>出身地</th><td>東京都</td></tr>
  <tr><th>別名</th><td>みかみゆあ、三上悠亞</td></tr>
</table>
"""


def test_extracts_common_labels():
    result = extract_profile(SAMPLE, "https://example.test/actress/1")
    assert result is not None
    fields = result.fields
    assert fields["birthday"] == "1993-08-16"
    assert fields["height"] == 159
    assert fields["bust"] == 88
    assert fields["waist"] == 58
    assert fields["hip"] == 86
    assert fields["cup"] == "C"
    assert fields["birthplace"] == "東京都"
    assert result.aliases == ["みかみゆあ", "三上悠亞"]


def test_measurements_inline_form():
    html = "<p>スリーサイズ: 88-58-86</p><p>誕生日 1990-05-02</p>"
    result = extract_profile(html)
    assert result is not None
    assert result.fields["bust"] == 88
    assert result.fields["waist"] == 58
    assert result.fields["hip"] == 86
    assert result.fields["birthday"] == "1990-05-02"


def test_rejects_impossible_numbers():
    html = "<p>身長 500cm</p><p>スリーサイズ B999 W999 H999</p><p>生年月日 2099年1月1日</p>"
    result = extract_profile(html)
    assert result is None or not {"height", "bust", "waist", "hip", "birthday"} & set(result.fields)


def test_returns_none_for_empty_page():
    assert extract_profile("<html><body><p>404 Not Found</p></body></html>") is None


def test_to_text_keeps_tag_boundaries():
    text = to_text("<tr><th>身長</th><td>159cm</td></tr>")
    assert "身長" in text and "159cm" in text
    assert "身長159" not in text
