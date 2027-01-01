"""新增站点的解析行为: wikidata 实体筛选、javbus 女优页字段。"""

from __future__ import annotations

from scraper.sources.javbus import parse_star
from scraper.sources.wikidata import parse_entity

ENTITY = {
    "id": "Q22128111",
    "labels": {"ja": {"value": "三上悠亜"}, "en": {"value": "Yua Mikami"}},
    "aliases": {"zh": [{"value": "三上悠亞"}], "ja": [{"value": "三上悠亜"}]},
    "claims": {
        "P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q5"}}}}],
        "P569": [{"mainsnak": {"datavalue": {"value": {"time": "+1993-08-16T00:00:00Z"}}}}],
        "P2048": [{"mainsnak": {"datavalue": {"value": {"amount": "+159"}}}}],
    },
}


def test_wikidata_entity_fields():
    result = parse_entity(ENTITY, "三上悠亜")
    assert result is not None
    assert result.fields == {"birthday": "1993-08-16", "height": 159}
    assert result.provider_id == "Q22128111"
    assert "三上悠亞" in result.aliases
    assert "三上悠亜" not in result.aliases  # 与 name 相同的别名不留在 aliases 里


def test_wikidata_rejects_non_human():
    film = {**ENTITY, "claims": {**ENTITY["claims"], "P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q11424"}}}}]}}
    assert parse_entity(film, "三上悠亜") is None


def test_wikidata_rejects_other_names():
    # 搜索接口对同名人物/作品都会返回,名字对不上就不能往这个人身上写
    assert parse_entity(ENTITY, "篠田ゆう") is None


def test_javbus_star_page():
    html = """
    <div class="info">
      <p><span class="header">生日:</span> 1993-08-16</p>
      <p><span class="header">身高:</span> 159cm</p>
      <p><span class="header">罩杯:</span> C</p>
      <p><span class="header">胸圍:</span> 88cm</p>
      <p><span class="header">腰圍:</span> 58cm</p>
      <p><span class="header">臀圍:</span> 86cm</p>
    </div>
    """
    result = parse_star(html, "https://www.javbus.com/star/abc123")
    assert result is not None
    assert result.fields["birthday"] == "1993-08-16"
    assert result.fields["height"] == 159
    assert result.fields["cup"] == "C"
    assert result.fields["bust"] == 88
    assert result.fields["waist"] == 58
    assert result.fields["hip"] == 86
    assert result.provider_id == "abc123"
