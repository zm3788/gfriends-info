"""站点适配器集合。

``gfriends`` 是同步函数(索引层),其余是
``async def profile(name, limiter, hints=()) -> SourceResult | None``。
``hints`` 是同一个人的别名: 能按列表文字挑结果的站(minnano / javdatabase / javdb)用它
提高命中,不额外发请求;不认别名的站(wikipedia / wikidata / javbus)只是同签名,忽略它。
新增站点只需在这里挂上模块并补进 ``aggregate.SITE_LIMITERS``。
"""

from scraper.sources import gfriends, javbus, javdatabase, javdb, minnano, wikidata, wikipedia

__all__ = ["gfriends", "javbus", "javdatabase", "javdb", "minnano", "wikidata", "wikipedia"]
