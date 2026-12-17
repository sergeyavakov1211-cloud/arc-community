"""
HTTP-сессия на curl_cffi (TLS fingerprint Chrome) + прокси.
"""
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

try:
    from curl_cffi import requests as curl_requests
except ImportError:  # pragma: no cover
    curl_requests = None


class HttpSession:
    """Обёртка над curl_cffi.requests.Session."""

    def __init__(
        self,
        *,
        impersonate: str = "chrome131",
        proxy: str | None = None,
        timeout: float = 60,
        default_headers: dict[str, str] | None = None,
    ) -> None:
        if curl_requests is None:
            raise ImportError("Установите curl_cffi: pip install curl_cffi")

        self.timeout = timeout
        self.impersonate = impersonate
        self.session = curl_requests.Session(impersonate=impersonate)
        self.session.headers.update(default_headers or {})
        if proxy:
            self.session.proxies = {"http": proxy, "https": proxy}
            # маскируем пароль в логах
            safe = proxy.split("@")[-1] if "@" in proxy else proxy[:40]
            logger.info("curl_cffi proxy → %s (impersonate=%s)", safe, impersonate)

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        json: Any = None,
        data: Any = None,
        params: dict[str, Any] | None = None,
        allow_redirects: bool = True,
    ) -> Any:
        return self.session.request(
            method=method.upper(),
            url=url,
            headers=headers,
            json=json,
            data=data,
            params=params,
            timeout=self.timeout,
            allow_redirects=allow_redirects,
        )

    def get(self, url: str, **kwargs: Any) -> Any:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> Any:
        return self.request("POST", url, **kwargs)

    def set_header(self, key: str, value: str) -> None:
        self.session.headers[key] = value

    def get_header(self, key: str, default: str | None = None) -> str | None:
        return self.session.headers.get(key, default)

    @property
    def headers(self) -> Any:
        return self.session.headers

    @property
    def cookies(self) -> Any:
        return self.session.cookies

    def cookies_to_list(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        jar = self.session.cookies
        try:
            for name, value in jar.get_dict().items():
                items.append({"name": name, "value": value, "domain": "", "path": "/"})
        except Exception:
            for c in jar:
                items.append(
                    {
                        "name": getattr(c, "name", ""),
                        "value": getattr(c, "value", ""),
                        "domain": getattr(c, "domain", None),
                        "path": getattr(c, "path", "/") or "/",
                    }
                )
        return items

    def load_cookies_from_list(self, cookies: list[dict[str, Any]]) -> None:
        for c in cookies:
            name = c.get("name", "")
            value = c.get("value", "")
            if not name:
                continue
            domain = c.get("domain") or ""
            path = c.get("path", "/")
            try:
                self.session.cookies.set(name, value, domain=domain, path=path)
            except Exception:
                self.session.cookies.set(name, value)
