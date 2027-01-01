"""浏览器指纹的 HTTP 会话,给"非浏览器 TLS 指纹就被掐"的站点用。

2027-01-01 实测:minnano-av.com 在普通 ``httpx`` / ``curl`` 下 TLS 握手直接被 RST
(``WinError 10054`` / ``curl: (35)``),但同一台机器上用浏览器能正常打开 ——
说明拦的是 TLS 指纹,不是 IP。用 ``curl_cffi`` 的 ``impersonate="chrome"``
复刻浏览器握手后,首页 200、搜索页 200、演员页能解析出完整字段。

这不是绕过验证码:遇到 Cloudflare 的 "请稍候…" 挑战页直接当站点失败,
只抓公开页面,并按站点限速。
"""

from __future__ import annotations

import asyncio
import time

from scraper.sources.base import SourceError, proxy_url

try:  # 没装 curl_cffi 时,依赖它的站点按"站点失败"处理,不影响其它站点
    from curl_cffi import requests as curl_requests
except ImportError:  # pragma: no cover
    curl_requests = None  # type: ignore[assignment]

CHALLENGE_MARKERS = ("请稍候", "Just a moment", "cf-browser-verification", "Checking your browser")
DEFAULT_IMPERSONATE = "chrome"


class BrowserSession:
    """带重试的浏览器指纹会话:SSL 被重置时重建连接再试。"""

    def __init__(self, impersonate: str = DEFAULT_IMPERSONATE, retries: int = 3, backoff: float = 2.0) -> None:
        self.impersonate = impersonate
        self.retries = max(1, retries)
        self.backoff = backoff
        self._session = None
        self._proxies: dict[str, str] | None = None
        proxy = proxy_url()
        if proxy:
            self._proxies = {"http": proxy, "https": proxy}

    def _ensure(self):
        if curl_requests is None:
            raise SourceError("未安装 curl_cffi,无法抓取需要浏览器指纹的站点")
        if self._session is None:
            self._session = curl_requests.Session(impersonate=self.impersonate, proxies=self._proxies)
        return self._session

    def _reset(self) -> None:
        if self._session is not None:
            try:
                self._session.close()
            except Exception:  # pragma: no cover
                pass
        self._session = None

    def get(self, url: str, timeout: float = 40.0) -> str:
        last: Exception | None = None
        for attempt in range(1, self.retries + 1):
            try:
                response = self._ensure().get(url, timeout=timeout)
            except Exception as exc:  # curl_cffi 的异常类型随版本变,统一收口
                last = exc
                self._reset()
                if attempt < self.retries:
                    time.sleep(self.backoff * attempt)
                continue
            if response.status_code >= 400:
                raise SourceError(f"{url} 状态 {response.status_code}")
            text = response.text
            if any(marker in text[:4000] for marker in CHALLENGE_MARKERS):
                raise SourceError(f"{url} 被 Cloudflare 挑战页拦住")
            return text
        raise SourceError(f"{url} 请求失败: {last}")

    async def aget(self, url: str, timeout: float = 40.0) -> str:
        """异步外壳:curl_cffi 是同步库,放线程里跑,保持与其它适配器一致的调用方式。"""
        return await asyncio.to_thread(self.get, url, timeout)

    def close(self) -> None:
        self._reset()
