"""
Сборка URL резидентского прокси (Сербия, RS).

Поддерживает:
  - SERBIA_PROXY_URL в .env (готовая строка)
  - шаблон в config.yaml (sticky session на profile_id)
  - proxy на аккаунте в БД (приоритет)
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
from typing import TYPE_CHECKING
from urllib.parse import quote

if TYPE_CHECKING:
    from config import AccountConfig, Config, ProxySettings

logger = logging.getLogger(__name__)


def _slug(s: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]", "", s)[:24]


def build_serbia_proxy_url(
    account: "AccountConfig",
    proxy_cfg: "ProxySettings",
    *,
    env_proxy_url: str | None = None,
) -> str | None:
    """Возвращает proxy URL или None."""
    if account.proxy:
        logger.debug("Прокси из профиля %s", account.email)
        return account.proxy.strip()

    if env_proxy_url:
        url = _apply_session_placeholders(env_proxy_url, account, proxy_cfg)
        logger.debug("Прокси из SERBIA_PROXY_URL для %s", account.email)
        return url

    if not proxy_cfg.enabled:
        return None

    if proxy_cfg.url:
        return _apply_session_placeholders(proxy_cfg.url, account, proxy_cfg)

    password = proxy_cfg.password or os.getenv(proxy_cfg.password_env or "PROXY_PASSWORD", "")
    if not proxy_cfg.host or not password:
        logger.warning("proxy.enabled, но не задан host/password (config или .env)")
        return None

    username = proxy_cfg.username_template.format(
        username_base=proxy_cfg.username_base,
        email=_slug(account.email.split("@")[0]),
        email_full=quote(account.email, safe=""),
        profile_id=account.profile_id or 0,
        session=_session_id(account, proxy_cfg),
        country=proxy_cfg.country.lower(),
        country_upper=proxy_cfg.country.upper(),
    )

    # Резидентный формат: user-country-rs-session-xxx
    scheme = proxy_cfg.scheme.rstrip("://")
    url = f"{scheme}://{quote(username, safe='')}:{quote(password, safe='')}@{proxy_cfg.host}:{proxy_cfg.port}"
    logger.info(
        "Прокси RS [%s] session=%s → %s:%s",
        account.email,
        _session_id(account, proxy_cfg),
        proxy_cfg.host,
        proxy_cfg.port,
    )
    return url


def _session_id(account: "AccountConfig", proxy_cfg: "ProxySettings") -> str:
    """Sticky session на аккаунт (резидентский IP не прыгает между запросами)."""
    if proxy_cfg.sticky_per_profile and account.profile_id:
        return f"p{account.profile_id}"
    if proxy_cfg.sticky_per_profile:
        h = hashlib.sha256(account.email.encode()).hexdigest()[:10]
        return f"e{h}"
    return _slug(account.email)[:12]


def _apply_session_placeholders(url: str, account: "AccountConfig", proxy_cfg: "ProxySettings") -> str:
    return url.format(
        username_base=proxy_cfg.username_base,
        email=_slug(account.email.split("@")[0]),
        profile_id=account.profile_id or 0,
        session=_session_id(account, proxy_cfg),
        country=proxy_cfg.country.lower(),
        country_upper=proxy_cfg.country.upper(),
    )


def resolve_proxy_for_account(config: "Config", account: "AccountConfig") -> str | None:
    env_url = os.getenv("SERBIA_PROXY_URL") or config.env.serbia_proxy_url
    global_p = config.env.global_proxy
    url = build_serbia_proxy_url(account, config.proxy, env_proxy_url=env_url)
    return url or global_p
