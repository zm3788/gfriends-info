"""站点适配器集合。

``gfriends`` 是同步函数(索引层),其余是 ``async def profile(name, limiter) -> SourceResult | None``。
新增站点只需在这里挂上模块并补进 ``aggregate.SITE_LIMITERS``。
"""

from scraper.sources import gfriends, javbus, javdatabase, javdb, minnano, wikidata, wikipedia

__all__ = ["gfriends", "javbus", "javdatabase", "javdb", "minnano", "wikidata", "wikipedia"]
