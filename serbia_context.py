"""
Сербский «отпечаток» браузера для HTTP и аналитики (RS / Europe/Belgrade).
"""
from __future__ import annotations

import random
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from config import SerbiaSettings

# Актуальный Chrome на Windows (латиница, как в Сербии)
CHROME_USER_AGENTS_RS = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/132.0.0.0 Safari/537.36",
)


def pick_serbian_user_agent() -> str:
    return random.choice(CHROME_USER_AGENTS_RS)


def serbian_browser_headers(
    settings: "SerbiaSettings",
    *,
    user_agent: str | None = None,
    referer: str | None = None,
    origin: str | None = None,
) -> dict[str, str]:
    ua = user_agent or pick_serbian_user_agent()
    headers = {
        "User-Agent": ua,
        "Accept-Language": settings.accept_language,
        "Accept": "*/*",
        "sec-ch-ua": settings.sec_ch_ua,
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": '"Windows"',
        "sec-fetch-site": "same-origin",
        "sec-fetch-mode": "cors",
        "sec-fetch-dest": "empty",
    }
    if referer:
        headers["Referer"] = referer
    if origin:
        headers["Origin"] = origin
    return headers


def serbian_graphql_extra_headers(settings: "SerbiaSettings") -> dict[str, str]:
    return {
        "x-locale": settings.site_locale,
        "Accept-Language": settings.accept_language,
    }


def serbian_user_traffic(
    settings: "SerbiaSettings",
    *,
    user_agent: str,
    refer_url: str,
    hubspot_utk: str = "",
) -> dict[str, Any]:
    """Поля userTrafficData при login/signup — как в DevTools, с RS-контекстом."""
    return {
        "referUrl": refer_url,
        "userAgent": user_agent,
        "hubspotUtk": hubspot_utk,
        "locale": settings.locale,
        "timezone": settings.timezone,
        "country": settings.country_code,
    }


def serbian_cdp_context(
    settings: "SerbiaSettings",
    *,
    user_agent: str,
    device_id: str,
    current_url: str,
    host: str,
    pathname: str,
) -> dict[str, Any]:
    """context в POST cdp.gradual-api.com/capture."""
    return {
        "os": "Windows",
        "os_version": "10.0",
        "browser": "Chrome",
        "device_type": "Desktop",
        "current_url": current_url,
        "host": host,
        "pathname": pathname,
        "raw_user_agent": user_agent,
        "browser_language": settings.locale,
        "browser_version": _chrome_major(user_agent),
        "timezone": settings.timezone,
        "locale": settings.locale,
        "country": settings.country_code,
        "lib": "web",
        "device_id": device_id,
    }


def _chrome_major(ua: str) -> int:
    import re

    m = re.search(r"Chrome/(\d+)", ua)
    return int(m.group(1)) if m else 131
