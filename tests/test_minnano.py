"""minnano 抽取器回归测试: 抓错数字必须被拦掉,不能污染分片。"""

from __future__ import annotations

from scraper.sources import minnano


def test_out_of_range_height_is_dropped():
    """真实踩过的坑: "メイメイ" 那页正则抓到 T100, height=100 被 validate 拦下整批回滚。"""
    html = """
    <html><body><table>
      <tr><td>生年月日</td><td>1990年5月6日</td></tr>
      <tr><td>サイズ</td><td>T100 B88(C)W58H86</td></tr>
    </table></body></html>
    """
    result = minnano.parse_profile(html, "https://www.minnano-av.com/actress1.html")
    assert result is not None
    assert "height" not in result.fields  # 100cm 不合理,丢掉
    assert result.fields["birthday"] == "1990-05-06"
    assert result.fields["bust"] == 88
    assert result.fields["cup"] == "C"


def test_normal_height_is_kept():
    html = """
    <html><body><table>
      <tr><td>生年月日</td><td>1998年3月18日</td></tr>
      <tr><td>サイズ</td><td>T158 B88(J) W59 H91</td></tr>
    </table></body></html>
    """
    result = minnano.parse_profile(html, "https://www.minnano-av.com/actress2.html")
    assert result is not None
    assert result.fields["height"] == 158
    assert result.fields["waist"] == 59
    assert result.fields["hip"] == 91


def test_no_fields_returns_none():
    result = minnano.parse_profile("<html><body>404</body></html>", "https://www.minnano-av.com/actress3.html")
    assert result is None
