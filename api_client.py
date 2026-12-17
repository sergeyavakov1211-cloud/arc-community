"""
HTTP-клиент community.arc.io (Gradual GraphQL + CDP analytics).

Перехват запросов (DevTools):
  1. F12 → Network → фильтр Fetch/XHR
  2. Выполните действие в UI
  3. ПКМ на запрос → Copy → Copy as cURL (bash)
  4. utils.curl.export_curl_to_python(curl) или обновите graphql_operations.OPERATIONS

Важно: сайт использует passwordless (email magic link), не пароль на форме.
Пароль в конфиге — для IMAP почты.
"""
from __future__ import annotations

import json
import logging
import random
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse
from email.utils import parseaddr

from config import AccountConfig, ArcSiteSettings, Config
from database import ProfileStore, get_store
from email_verifier import EmailAuthResult, EmailVerifier
from graphql_operations import build_payload, OPERATIONS
from http_session import HttpSession
from proxy_resolver import resolve_proxy_for_account
from random_profile import generate_serbian_signup_profile
from serbia_context import (
    pick_serbian_user_agent,
    serbian_browser_headers,
    serbian_cdp_context,
    serbian_graphql_extra_headers,
    serbian_user_traffic,
)
from capsolver_client import (
    CapSolverClient,
    CapSolverError,
    classify_captcha_page,
    extract_turnstile_sitekey,
    is_api_forbidden_not_cf,
)
from utils.curl import export_curl_to_python

logger = logging.getLogger(__name__)

CAPTCHA_MARKERS = (
    "captcha",
    "challenge-platform",
    "cf-challenge",
    "turnstile",
    "hcaptcha",
    "Checking your Browser",
)

class CaptchaDetectedError(RuntimeError):
    """Капча не решена (CapSolver выключен, нет ключа или ошибка API)."""


@dataclass
class SessionContext:
    session_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    device_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    anonymous_id: str | None = None
    tenant_user_id: str | None = None
    user_id: str | None = None
    authenticated: bool = False


class ArcAPIClient:
    """
    Клиент API Arc Community.

    ENDPOINTS — все URL в одном месте; при смене API обновите здесь или в config.yaml → site.
    """

    ENDPOINTS = {
        "base": "https://community.arc.io",
        "graphql": "https://community.arc.io/api/graphql",
        "login_page": "https://community.arc.io/login",
        "login_callback": "https://community.arc.io/login/callback",
        "user_ping": "https://community.arc.io/api/user/ping",
        "cdp_capture": "https://cdp.gradual-api.com/capture",
        # REST-заглушки (если появятся отдельные REST — замените из cURL):
        "like_post": "https://community.arc.io/api/graphql",  # через voteContentComment
        "comment_post": "https://community.arc.io/api/graphql",
        "add_friend": "https://community.arc.io/api/graphql",  # TODO: перехватить
        "send_message": "https://community.arc.io/api/graphql",  # TODO: перехватить
        "watch_video": "https://cdp.gradual-api.com/capture",
        "read_article": "https://cdp.gradual-api.com/capture",
    }

    def __init__(
        self,
        config: Config,
        account: AccountConfig,
        *,
        store: ProfileStore | None = None,
        max_retries: int = 3,
        retry_backoff: float = 1.5,
    ) -> None:
        self.config = config
        self.account = account
        self.site: ArcSiteSettings = config.site
        self.store = store or get_store(config.env.database_path, crypto=config.crypto)
        self.profile_id = account.profile_id
        self.max_retries = max_retries
        self.retry_backoff = retry_backoff
        self.ctx = SessionContext(anonymous_id=str(uuid.uuid4()))
        self.serbia = config.serbia
        self._user_agent = pick_serbian_user_agent()
        self._apply_endpoints_from_config()
        self._proxy_url = resolve_proxy_for_account(config, account)
        self.http: HttpSession | None = None
        self._fingerprint_logged = False
        self._captcha_token: str | None = None
        self._capsolver: CapSolverClient | None = None
        self._cf_clearance_ok = False
        self._solving_captcha = False
        self._disable_cloudflare_task = False
        self._setup_session()
        self.email_verifier = EmailVerifier(config.imap)
        self._restore_session_from_db()

    def _apply_endpoints_from_config(self) -> None:
        base = self.site.base_url.rstrip("/")
        self.ENDPOINTS["base"] = base
        self.ENDPOINTS["graphql"] = f"{base}{self.site.graphql_path}"
        self.ENDPOINTS["login_page"] = f"{base}{self.site.login_path}"
        self.ENDPOINTS["login_callback"] = f"{base}{self.site.login_callback_path}"
        self.ENDPOINTS["user_ping"] = f"{base}{self.site.user_ping_path}"
        self.ENDPOINTS["cdp_capture"] = self.site.cdp_capture_url

    def _setup_session(self) -> None:
        base_headers = serbian_browser_headers(
            self.serbia,
            user_agent=self._user_agent,
            origin=self.site.base_url,
        )
        self.http = HttpSession(
            impersonate=self.config.http.impersonate,
            proxy=self._proxy_url,
            timeout=self.config.http.timeout,
            default_headers=base_headers,
        )
        if self._proxy_url:
            logger.info(
                "Сессия RS: locale=%s tz=%s proxy=да",
                self.serbia.locale,
                self.serbia.timezone,
            )
        else:
            logger.warning("Прокси не задан — IP может не быть из Сербии")

    def _cookies_to_session(self, cookies: list[dict[str, Any]]) -> None:
        assert self.http is not None
        self.http.load_cookies_from_list(cookies)

    def _cookies_from_session(self) -> list[dict[str, Any]]:
        assert self.http is not None
        return self.http.cookies_to_list()

    def _session_context_to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.ctx.session_id,
            "device_id": self.ctx.device_id,
            "anonymous_id": self.ctx.anonymous_id,
            "tenant_user_id": self.ctx.tenant_user_id,
            "user_id": self.ctx.user_id,
            "authenticated": self.ctx.authenticated,
        }

    def _apply_session_context(self, data: dict[str, Any]) -> None:
        if data.get("session_id"):
            self.ctx.session_id = data["session_id"]
        if data.get("device_id"):
            self.ctx.device_id = data["device_id"]
        if data.get("anonymous_id"):
            self.ctx.anonymous_id = data["anonymous_id"]
        if data.get("tenant_user_id"):
            self.ctx.tenant_user_id = data["tenant_user_id"]
        if data.get("user_id"):
            self.ctx.user_id = data["user_id"]
        self.ctx.authenticated = bool(data.get("authenticated"))

    def persist_session(self) -> None:
        if not self.profile_id:
            return
        assert self.http is not None
        self.store.save_session(
            self.profile_id,
            self._cookies_from_session(),
            self._session_context_to_dict(),
            self.http.get_header("User-Agent", self._user_agent) or self._user_agent,
            encrypt=self.config.encryption.encrypt_sessions,
        )

    def _restore_session_from_db(self) -> bool:
        if not self.profile_id:
            return False
        stored = self.store.load_session(self.profile_id)
        if not stored or not stored.cookies:
            return False
        assert self.http is not None
        if stored.user_agent:
            self.http.set_header("User-Agent", stored.user_agent)
            self._user_agent = stored.user_agent
        self._cookies_to_session(stored.cookies)
        self._apply_session_context(stored.session_context)
        logger.info("Cookies загружены из БД для %s", self.account.email)
        return True

    def try_session_valid(self) -> bool:
        """Проверка сохранённой сессии без повторного логина."""
        assert self.http is not None
        if not self.ctx.authenticated and not self.http.cookies_to_list():
            return False
        try:
            data = self.graphql("MyTenantUser", referer=f"{self.site.base_url}/home")
            user = (data.get("data") or {}).get("tenantUser")
            if user and user.get("id"):
                self.ctx.user_id = user.get("id")
                self.ctx.tenant_user_id = user.get("id")
                self.ctx.authenticated = True
                if self.profile_id:
                    self.store.update_profile_fields(
                        self.profile_id,
                        arc_user_id=user.get("id"),
                    )
                self.persist_session()
                logger.info("Сессия из БД активна: %s", user.get("email", self.account.email))
                return True
        except Exception as exc:
            logger.debug("Сессия из БД недействительна: %s", exc)
        return False

    def _reset_for_fresh_login(self) -> None:
        """Сбрасывает сессионные артефакты перед новым passwordless-login."""
        assert self.http is not None
        try:
            self.http.session.cookies.clear()
        except Exception:
            pass
        self._captcha_token = None
        self._cf_clearance_ok = False
        self._disable_cloudflare_task = False
        self.ctx.authenticated = False

    # ------------------------------------------------------------------ HTTP core
    def _log_serbia_fingerprint_once(self, headers: dict[str, str]) -> None:
        if self._fingerprint_logged:
            return
        self._fingerprint_logged = True
        proxy_tail = ""
        if self._proxy_url and "@" in self._proxy_url:
            proxy_tail = self._proxy_url.split("@", 1)[1]
        logger.info(
            "RS fingerprint → Accept-Language=%s | x-locale=%s | tz=%s | country=%s | proxy=%s",
            headers.get("Accept-Language", self.serbia.accept_language),
            headers.get("x-locale", self.serbia.site_locale),
            self.serbia.timezone,
            self.serbia.country_code,
            proxy_tail or "нет",
        )

    def _random_delay(self) -> None:
        d = self.config.bot.delays
        time.sleep(random.uniform(d.min_seconds, d.max_seconds))

    def _get_capsolver(self) -> CapSolverClient | None:
        cap = self.config.captcha
        if not cap.enabled or not cap.api_key:
            return None
        if self._capsolver is None:
            self._capsolver = CapSolverClient(
                cap.api_key,
                poll_interval=cap.poll_interval,
                max_wait=cap.max_wait_seconds,
            )
        return self._capsolver

    def _has_cf_clearance(self) -> bool:
        assert self.http is not None
        try:
            jar = self.http.session.cookies.get_dict()
            if jar.get("cf_clearance"):
                return True
        except Exception:
            pass
        for c in self.http.cookies_to_list():
            if c.get("name") == "cf_clearance" and c.get("value"):
                return True
        return False

    def _response_has_captcha(self, response: Any) -> bool:
        if self._solving_captcha:
            return False
        text = getattr(response, "text", None) or ""
        low = text[:12000].lower()
        url = (getattr(response, "url", "") or "").lower()
        status = getattr(response, "status_code", 0) or 0

        if any(m in low or m in url for m in CAPTCHA_MARKERS):
            return True
        if classify_captcha_page(text):
            return True

        # Уже есть cf_clearance — 403 чаще от API, не от Cloudflare
        if self._has_cf_clearance() and is_api_forbidden_not_cf(status, text):
            return False
        if self._cf_clearance_ok and is_api_forbidden_not_cf(status, text):
            return False
        # Если уже есть x-captcha-token и API всё равно отвечает JSON Forbidden,
        # повторное решение Turnstile обычно бесполезно.
        if self._captcha_token and is_api_forbidden_not_cf(status, text):
            return False

        cap = self.config.captcha
        if status in (403, 503) and cap.enabled and cap.api_key and self._proxy_url:
            if not self._cf_clearance_ok and cap.prefer_cloudflare_challenge:
                return True
        return False

    def _captcha_extra_headers(self) -> dict[str, str]:
        if not self._captcha_token:
            return {}
        name = self.config.captcha.header_name
        return {name: self._captcha_token} if name else {}

    def _apply_captcha_solution(self, solution: dict[str, Any]) -> None:
        assert self.http is not None
        cookies: dict[str, str] = {}
        raw_cookies = solution.get("cookies") or {}
        if isinstance(raw_cookies, dict):
            cookies.update({str(k): str(v) for k, v in raw_cookies.items()})

        token = solution.get("token") or solution.get("gRecaptchaResponse")

        host = urlparse(self.site.base_url).hostname or "community.arc.io"
        parent = "." + ".".join(host.split(".")[-2:]) if host.count(".") >= 1 else host
        for name, value in cookies.items():
            for domain in (host, parent, ""):
                try:
                    self.http.session.cookies.set(name, value, domain=domain or None, path="/")
                except Exception:
                    try:
                        self.http.session.cookies.set(name, value)
                    except Exception:
                        pass
            if name == "cf_clearance":
                self._cf_clearance_ok = True
                logger.info("CapSolver: cf_clearance установлен")

        if cookies:
            logger.info("CapSolver: cookies → %s", ", ".join(cookies.keys()))

        if token and self.config.captcha.header_name:
            self._captcha_token = str(token)
            self.http.set_header(self.config.captcha.header_name, self._captcha_token)
            logger.info("CapSolver: Turnstile → %s", self.config.captcha.header_name)

        ua = solution.get("userAgent")
        if ua:
            self.http.set_header("User-Agent", ua)
            self._user_agent = ua

    def _fetch_challenge_html(self, page_url: str, referer: str | None) -> str:
        """Скачать HTML страницы challenge (без рекурсии solve)."""
        assert self.http is not None
        self._solving_captcha = True
        try:
            resp = self.http.request(
                "GET",
                page_url,
                headers=self._refresh_dynamic_headers(referer or page_url),
                allow_redirects=True,
            )
            return getattr(resp, "text", None) or ""
        except Exception as exc:
            logger.warning("Не удалось загрузить challenge HTML: %s", exc)
            return ""
        finally:
            self._solving_captcha = False

    def _solve_cloudflare_challenge(
        self,
        *,
        page_url: str,
        referer: str | None,
        html: str,
    ) -> bool:
        """AntiCloudflareTask → cf_clearance (тот же прокси, что у бота)."""
        if not self._proxy_url:
            logger.error("AntiCloudflareTask: нужен резидентный прокси на аккаунте")
            return False
        client = self._get_capsolver()
        if not client:
            return False

        if not html or "just a moment" not in html.lower():
            html = self._fetch_challenge_html(page_url, referer) or html
        if not html:
            html = '<html><title>Just a moment...</title></html>'

        ua = self.http.get_header("User-Agent", self._user_agent) if self.http else self._user_agent
        logger.info(
            "CapSolver: AntiCloudflareTask (прокси RS, HTML %s байт)",
            len(html),
        )
        try:
            solution = client.solve_cloudflare_challenge(
                website_url=page_url,
                proxy=self._proxy_url,
                user_agent=ua,
                html=html,
            )
            self._apply_captcha_solution(solution)
            return self._has_cf_clearance()
        except CapSolverError as exc:
            logger.error("CapSolver AntiCloudflareTask: %s", exc)
            if "invalid html" in str(exc).lower():
                self._disable_cloudflare_task = True
                logger.info(
                    "AntiCloudflareTask отключён для этой сессии: CapSolver не принимает HTML challenge"
                )
            return False

    def _solve_turnstile(self, *, page_url: str, html: str) -> bool:
        cap_cfg = self.config.captcha
        client = self._get_capsolver()
        if not client:
            return False
        site_key = extract_turnstile_sitekey(html, cap_cfg.turnstile_site_key)
        if not site_key:
            return False
        metadata: dict[str, str] = {}
        if cap_cfg.metadata_action:
            metadata["action"] = cap_cfg.metadata_action
        try:
            solution = client.solve_turnstile(
                website_url=page_url,
                website_key=site_key,
                proxy=self._proxy_url,
                metadata=metadata or None,
            )
            self._apply_captcha_solution(solution)
            return bool(self._captcha_token)
        except CapSolverError as exc:
            logger.error("CapSolver Turnstile: %s", exc)
            return False

    def ensure_cloudflare_clearance(self, referer: str | None = None) -> bool:
        """Один раз за сессию: cf_clearance через AntiCloudflareTask."""
        if self._cf_clearance_ok or self._has_cf_clearance():
            self._cf_clearance_ok = True
            return True
        cap = self.config.captcha
        if not cap.enabled or not cap.api_key or not self._proxy_url:
            return False
        page_url = cap.website_url or f"{self.site.base_url.rstrip('/')}{self.site.login_path}"
        html = self._fetch_challenge_html(page_url, referer)
        if html and not classify_captcha_page(html) and "just a moment" not in html.lower():
            logger.info("Cloudflare challenge не нужен — страница login загрузилась")
            return True
        return self._solve_cloudflare_challenge(page_url=page_url, referer=referer, html=html)

    def _solve_captcha(self, response: Any, referer: str | None) -> bool:
        """Решение через CapSolver. True — можно повторить запрос."""
        cap_cfg = self.config.captcha
        client = self._get_capsolver()
        if not client:
            logger.error(
                "Капча на %s — задайте CAPSOLVER_API_KEY в .env или captcha.enabled=false",
                getattr(response, "url", ""),
            )
            return False

        html = getattr(response, "text", None) or ""
        page_url = referer or cap_cfg.website_url or f"{self.site.base_url}/login"
        status = getattr(response, "status_code", 0) or 0
        kind = classify_captcha_page(html)

        # Приоритет: AntiCloudflareTask + тот же прокси (cf_clearance)
        use_cf = bool(
            self._proxy_url
            and cap_cfg.prefer_cloudflare_challenge
            and not self._disable_cloudflare_task
            and (
                kind == "cloudflare_challenge"
                or (
                    status in (403, 503)
                    and not is_api_forbidden_not_cf(status, html)
                    and "just a moment" in html.lower()
                )
                or not self._cf_clearance_ok
            )
        )
        if use_cf and not self._cf_clearance_ok:
            if self._solve_cloudflare_challenge(page_url=page_url, referer=referer, html=html):
                return True
            logger.warning("AntiCloudflareTask не удался, пробуем Turnstile...")

        if kind == "turnstile" or extract_turnstile_sitekey(html, cap_cfg.turnstile_site_key):
            if not html or not extract_turnstile_sitekey(html, cap_cfg.turnstile_site_key):
                html = self._fetch_challenge_html(page_url, referer) or html
            if self._solve_turnstile(page_url=page_url, html=html):
                return True

        if self._has_cf_clearance():
            return True
        return False

    def _handle_captcha_or_raise(self, response: Any, referer: str | None) -> None:
        if not self._response_has_captcha(response):
            return
        if self._solve_captcha(response, referer):
            if self._has_cf_clearance():
                logger.info("Cloudflare пройден (cf_clearance), повтор запроса...")
            else:
                logger.info("Капча решена (Turnstile), повтор запроса...")
            return
        if not self.config.env.captcha_stop:
            logger.warning("Капча не решена, CAPTCHA_STOP=false — продолжаем")
            return
        raise CaptchaDetectedError(
            "Не удалось пройти Cloudflare (AntiCloudflareTask). "
            "Проверьте CAPSOLVER_API_KEY, sticky RS-прокси и CAPTCHA_TURNSTILE_SITE_KEY."
        )

    def _refresh_dynamic_headers(self, referer: str | None = None) -> dict[str, str]:
        ts = int(time.time() * 1000)
        nonce_suffix = "".join(random.choices("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789", k=16))
        hdrs = {
            "x-client": self.site.client_version,
            "x-tenant-id": self.site.tenant_id,
            "x-session-id": self.ctx.session_id,
            "x-request-id": str(uuid.uuid4()),
            "x-nonce": f"basic.{uuid.uuid4().hex}.{nonce_suffix}.{ts}",
            "Origin": self.site.base_url,
            "Referer": referer or f"{self.site.base_url}/",
        }
        hdrs.update(serbian_graphql_extra_headers(self.serbia))
        hdrs.update(self._captcha_extra_headers())
        return hdrs

    def _auth_graphql_headers(self) -> dict[str, str]:
        """Заголовки auth-операций в едином профиле с текущей сессией."""
        ua = self.http.get_header("User-Agent", self._user_agent) if self.http else self._user_agent
        return {
            "Accept": "*/*",
            "Accept-Language": self.serbia.accept_language,
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
            "Priority": "u=1, i",
            "User-Agent": ua,
            "sec-ch-ua": self.serbia.sec_ch_ua,
            "sec-ch-ua-mobile": "?0",
            "sec-ch-ua-platform": '"Windows"',
            "Sec-Fetch-Dest": "empty",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Site": "same-origin",
            "x-locale": self.serbia.site_locale,
        }

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        json_body: Any = None,
        data: Any = None,
        params: dict[str, Any] | None = None,
        referer: str | None = None,
        expected_status: tuple[int, ...] = (200, 201, 204),
        allow_redirects: bool = True,
    ) -> Any:
        """GET/POST через curl_cffi (Chrome TLS) + прокси RS."""
        assert self.http is not None
        last_exc: Exception | None = None
        captcha_attempts = 0
        max_captcha = self.config.captcha.max_retries_per_request
        last_status: int | None = None
        last_body_preview: str = ""
        for attempt in range(1, self.max_retries + 1):
            try:
                self._random_delay()
                hdrs = self._refresh_dynamic_headers(referer)
                if headers:
                    hdrs.update(headers)
                self._log_serbia_fingerprint_once(hdrs)
                response = self.http.request(
                    method.upper(),
                    url,
                    headers=hdrs,
                    json=json_body,
                    data=data,
                    params=params,
                    allow_redirects=allow_redirects,
                )
                last_status = getattr(response, "status_code", None)
                last_body_preview = (getattr(response, "text", "") or "")[:300]
                if self._response_has_captcha(response):
                    captcha_attempts += 1
                    if captcha_attempts > max_captcha:
                        raise CaptchaDetectedError(
                            f"Капча: превышен лимит попыток ({max_captcha})"
                        )
                    self._handle_captcha_or_raise(response, referer)
                    continue
                if response.status_code in (401, 403):
                    logger.warning("HTTP %s %s — возможно сессия истекла", response.status_code, url)
                    self.ctx.authenticated = False
                if response.status_code not in expected_status:
                    logger.error(
                        "Неожиданный ответ %s %s: %s",
                        response.status_code,
                        url,
                        response.text[:500],
                    )
                return response
            except (Exception, CaptchaDetectedError) as exc:
                last_exc = exc
                if isinstance(exc, CaptchaDetectedError):
                    raise
                err = str(exc)
                if "CONNECT tunnel failed" in err or "response 410" in err:
                    logger.error(
                        "Прокси недоступен (410/туннель). Обновите session в data/proxies.txt"
                    )
                logger.warning("Сеть (попытка %s/%s): %s", attempt, self.max_retries, exc)
                time.sleep(self.retry_backoff * attempt)
        if captcha_attempts > 0 and last_status in (401, 403, 503):
            raise CaptchaDetectedError(
                f"После {captcha_attempts} решений капчи сервер всё ещё возвращает "
                f"{last_status} для {url}. Ответ: {last_body_preview}"
            ) from last_exc
        raise RuntimeError(f"Запрос не удался: {url}") from last_exc

    def get(self, url: str, **kwargs: Any) -> Any:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> Any:
        return self.request("POST", url, **kwargs)

    def _user_traffic(self, refer_url: str) -> dict[str, Any]:
        ua = self.http.get_header("User-Agent", self._user_agent) if self.http else self._user_agent
        hubspot_utk = ""
        if self.http is not None:
            try:
                hubspot_utk = self.http.session.cookies.get("hubspotutk") or ""
            except Exception:
                hubspot_utk = ""
        return serbian_user_traffic(
            self.serbia,
            user_agent=ua,
            refer_url=refer_url,
            hubspot_utk=hubspot_utk,
        )

    def _auth_user_traffic(self) -> dict[str, Any]:
        """userTrafficData для tenantUserSignIn в том же профиле, что у сессии."""
        ua = self.http.get_header("User-Agent", self._user_agent) if self.http else self._user_agent
        hubspot_utk = ""
        if self.http is not None:
            try:
                hubspot_utk = self.http.session.cookies.get("hubspotutk") or ""
            except Exception:
                hubspot_utk = ""
        payload: dict[str, Any] = {"userAgent": ua}
        if hubspot_utk:
            payload["hubspotUtk"] = hubspot_utk
        return payload

    # -------------------------------------------------------------- GraphQL
    def graphql(
        self,
        operation_name: str,
        variables: dict[str, Any] | None = None,
        *,
        referer: str | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        payload = build_payload(operation_name, variables)
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if extra_headers:
            headers.update(extra_headers)
        if OPERATIONS.get(operation_name, {}).get("_placeholder"):
            logger.warning(
                "Операция %s — заглушка. Перехватите реальный query в DevTools.",
                operation_name,
            )
        resp = self.post(
            self.ENDPOINTS["graphql"],
            json_body=payload,
            headers=headers,
            referer=referer,
        )
        data = resp.json()
        if "errors" in data:
            logger.error("GraphQL errors [%s]: %s", operation_name, data["errors"])
        return data

    def extract_csrf_from_html(self, html: str) -> str | None:
        """Извлекает CSRF / nonce из HTML или meta (Next.js)."""
        patterns = [
            r'"csrfToken"\s*:\s*"([^"]+)"',
            r'name="csrf-token"\s+content="([^"]+)"',
            r'__NEXT_DATA__[^>]*>(\{.*?\})</script>',
        ]
        for p in patterns[:2]:
            m = re.search(p, html, re.DOTALL)
            if m:
                return m.group(1)
        m = re.search(patterns[2], html, re.DOTALL)
        if m:
            try:
                nd = json.loads(m.group(1))
                return nd.get("props", {}).get("pageProps", {}).get("csrfToken")
            except json.JSONDecodeError:
                pass
        return None

    # -------------------------------------------------------------- Auth
    def login(self, email: str | None = None, password: str | None = None) -> SessionContext:
        """
        Passwordless login:
          1. GET /login
          2. mutation tenantUserSignIn
          3. IMAP → magic link
          4. GET callback → cookies

        password — пароль IMAP (если None, берётся account.email_password).
        """
        if self.try_session_valid():
            return self.ctx

        email = email or self.account.email
        imap_password = password or self.account.email_password
        self._reset_for_fresh_login()

        auth_return_to = f"{self.site.base_url.rstrip('/')}/home"
        login_url = f"{self.ENDPOINTS['login_page']}?returnTo={auth_return_to}"
        referer = self.site.return_to
        self.ensure_cloudflare_clearance(referer=login_url)
        page = self.get(login_url, referer=referer)
        csrf = self.extract_csrf_from_html(page.text)
        if csrf:
            logger.debug("CSRF/meta из HTML: %s...", csrf[:20])

        self.graphql(
            "GetAvailableTenantAuthMethods",
            {
                "tenantId": self.site.tenant_id,
                "emailDomain": parseaddr(email)[1].split("@")[-1].lower(),
            },
            referer=login_url,
            extra_headers=self._auth_graphql_headers(),
        )
        self.graphql(
            "CheckEmail",
            {"tenantId": self.site.tenant_id, "email": email},
            referer=login_url,
            extra_headers=self._auth_graphql_headers(),
        )

        sign_in_vars = {
            "email": email,
            "callbackURL": self.ENDPOINTS["login_callback"],
            "returnTo": auth_return_to,
            "tenantSlug": self.site.tenant_slug,
            "application": self.site.application,
            "userTrafficData": self._auth_user_traffic(),
        }
        result = self.graphql(
            "tenantUserSignIn",
            sign_in_vars,
            referer=login_url,
            extra_headers=self._auth_graphql_headers(),
        )
        logger.info("tenantUserSignIn: %s", result.get("data"))
        sign_in_data = (result.get("data") or {}).get("tenantUserSignIn")
        if not sign_in_data:
            raise RuntimeError(
                "tenantUserSignIn вернул пустой ответ (403/forbidden). "
                "Письмо не будет отправлено."
            )

        auth = self.email_verifier.wait_for_auth(
            email,
            imap_password,
        )
        self._complete_passwordless_auth(auth, referer=login_url)
        self.ctx.authenticated = True
        self._sync_user_ids()
        self.persist_session()
        return self.ctx

    def build_signup_info(
        self,
        *,
        randomize: bool = False,
        female_chance: float = 0.45,
    ) -> dict[str, Any]:
        """Собирает signUpInfo: случайный сербский профиль или поля из account."""
        reg = self.config.bot.registration
        use_random = randomize or reg.randomize_profile

        if use_random:
            generated = generate_serbian_signup_profile(
                female_chance=female_chance or reg.female_name_chance,
            )
            logger.info(
                "Рандом профиль: %s %s | %s @ %s",
                generated.first_name,
                generated.last_name,
                generated.position,
                generated.company,
            )
            if reg.save_to_database and self.profile_id:
                from random_profile import apply_random_profile_to_account_fields

                fields = apply_random_profile_to_account_fields(generated)
                self.store.update_profile_fields(self.profile_id, **fields)
                self.account.first_name = fields["first_name"]
                self.account.last_name = fields["last_name"]
                self.account.position = fields["position"]
                self.account.company = fields["company"]
            return generated.to_signup_info(
                self.account.email,
                self.account.linkedin_url,
            )

        return {
            "firstName": self.account.first_name or "User",
            "lastName": self.account.last_name or "Bot",
            "position": self.account.position or "Member",
            "company": self.account.company or "",
            "linkedInUrl": self.account.linkedin_url or "",
            "email": self.account.email,
        }

    def register(
        self,
        sign_up_info: dict[str, Any] | None = None,
        *,
        randomize: bool = False,
    ) -> SessionContext:
        """Регистрация tenantUserSignUp + подтверждение по email."""
        info = sign_up_info or self.build_signup_info(randomize=randomize)
        login_url = f"{self.ENDPOINTS['login_page']}?returnTo={self.site.return_to}"
        self.get(login_url, referer=self.site.return_to)

        variables = {
            "signUpInfo": info,
            "callbackURL": self.ENDPOINTS["login_callback"],
            "returnTo": self.site.return_to,
            "tenantSlug": self.site.tenant_slug,
            "application": self.site.application,
            "withoutEmail": False,
            "userTrafficData": self._user_traffic(self.site.return_to),
        }
        self.graphql("tenantUserSignUp", variables, referer=login_url)

        auth = self.email_verifier.wait_for_auth(
            self.account.email,
            self.account.email_password,
        )
        self._complete_passwordless_auth(auth, referer=login_url)
        self.ctx.authenticated = True
        self._sync_user_ids()
        self.persist_session()
        return self.ctx

    def _complete_passwordless_auth(self, auth: EmailAuthResult, referer: str) -> None:
        if auth.magic_link:
            logger.info(
                "Клик Sign in → GET %s (%s)",
                auth.magic_link,
                auth.link_source or "link",
            )
            # /l/{code} редиректит на /login/callback и выставляет cookies
            resp = self.get(auth.magic_link, referer=referer, allow_redirects=True)
            if resp.status_code not in (200, 302):
                logger.warning("Callback status %s", resp.status_code)
            return

        if auth.otp_code:
            logger.info("OTP код: пробуем verifyPasswordlessToken (заглушка)...")
            data = self.graphql(
                "verifyPasswordlessToken",
                {
                    "token": auth.otp_code,
                    "callbackURL": self.ENDPOINTS["login_callback"],
                },
                referer=referer,
            )
            if data.get("errors"):
                raise RuntimeError(
                    "OTP получен, но mutation verifyPasswordlessToken не настроена. "
                    "Перехватите запрос на /login/callback в DevTools."
                )
            return

        raise RuntimeError("В письме не найдена ссылка и не найден OTP")

    def _sync_user_ids(self) -> None:
        data = self.graphql("MyTenantUser", referer=f"{self.site.base_url}/home/profile")
        user = (data.get("data") or {}).get("tenantUser")
        if user:
            self.ctx.user_id = user.get("id")
            self.ctx.tenant_user_id = user.get("id")
            logger.info("Авторизован как %s (id=%s)", user.get("email"), user.get("id"))
            if self.profile_id:
                self.store.update_profile_fields(
                    self.profile_id,
                    arc_user_id=user.get("id") or "",
                    first_name=user.get("firstName") or self.account.first_name,
                    last_name=user.get("lastName") or self.account.last_name,
                    position=user.get("position") or self.account.position,
                )
            self.persist_session()

    def ping(self) -> None:
        """Keep-alive как в HAR: GET /api/user/ping?t=..."""
        ts = int(time.time() * 1000)
        self.get(f"{self.ENDPOINTS['user_ping']}?t={ts}")

    # -------------------------------------------------------------- Actions (stubs + real)
    def like_post(self, post_id: str, *, record_slug: str | None = None) -> dict[str, Any]:
        """Лайк комментария/контента — замените operation после перехвата vote mutation."""
        logger.info("like_post(%s) — используйте voteContentComment", post_id)
        return self.graphql(
            "voteContentComment",
            {"commentId": post_id, "voteType": "UP"},
            referer=self.site.base_url,
        )

    def comment_post(
        self,
        post_id: str,
        text: str,
        *,
        record_slug: str = "",
        record_type: str = "LVTenantVideo",
    ) -> dict[str, Any]:
        return self.graphql(
            "createContentComment",
            {
                "input": {
                    "recordId": post_id,
                    "recordSlug": record_slug,
                    "recordType": record_type,
                    "content": text,
                    "tenantId": self.site.tenant_id,
                }
            },
        )

    def add_friend(self, user_id: str) -> dict[str, Any]:
        logger.warning("add_friend(%s): перехватите mutation в DevTools", user_id)
        return {"_stub": True, "user_id": user_id}

    def send_message(self, user_id: str, text: str) -> dict[str, Any]:
        logger.warning("send_message(%s): перехватите mutation в DevTools", user_id)
        return {"_stub": True, "user_id": user_id, "text": text}

    def watch_video(
        self,
        video_id: str,
        *,
        video_slug: str,
        video_name: str = "",
    ) -> Any:
        """
        Имитация просмотра — CDP capture (из HAR checkvideo).
        video_id — Mongo id из TenantVideoDetail.
        """
        path = f"/home/videos/{video_slug}"
        url = f"{self.site.base_url}{path}"
        ua = self.http.get_header("User-Agent", self._user_agent) if self.http else self._user_agent
        payload = {
            "activity_type": "user_action_track",
            "message_id": str(uuid.uuid4()),
            "tenant_id": self.site.tenant_id,
            "api_key": self.site.cdp_api_key,
            "original_timestamp": time.strftime("%Y-%m-%dT%H:%M:%S.000", time.gmtime()),
            "sent_at": time.strftime("%Y-%m-%dT%H:%M:%S.000", time.gmtime()),
            "properties": {
                "tracked_action_type": "Video Viewed",
                "tracked_action_payload": {
                    "videoSlug": video_slug,
                    "videoName": video_name,
                    "videoTags": [],
                    "videoId": video_id,
                },
            },
            "context": serbian_cdp_context(
                self.serbia,
                user_agent=ua,
                device_id=self.ctx.device_id or "",
                current_url=url,
                host=urlparse(self.site.base_url).netloc,
                pathname=path,
            ),
            "tenant_user_id": self.ctx.tenant_user_id,
            "user_id": self.ctx.user_id,
            "anonymous_id": self.ctx.anonymous_id,
            "project_name": "gradual",
        }
        params = {"ip": "1", "_": str(int(time.time() * 1000))}
        headers = {
            "Content-Type": "application/json",
            "x_client": self.site.client_version,
            "x_nonce": self._refresh_dynamic_headers()["x-nonce"],
        }
        return self.post(
            self.ENDPOINTS["cdp_capture"],
            json_body=payload,
            headers=headers,
            params=params,
            referer=f"{self.site.base_url}/",
        )

    def read_article(self, article_id: str, *, article_slug: str = "") -> Any:
        """Аналогично watch — page_view / Article Viewed (настройте tracked_action_type из HAR)."""
        path = f"/home/articles/{article_slug}" if article_slug else "/home/content"
        payload = {
            "activity_type": "page_view",
            "message_id": str(uuid.uuid4()),
            "tenant_id": self.site.tenant_id,
            "api_key": self.site.cdp_api_key,
            "properties": {
                "path": path,
                "url": f"{self.site.base_url}{path}",
            },
            "context": {"device_id": self.ctx.device_id},
            "tenant_user_id": self.ctx.tenant_user_id,
            "user_id": self.ctx.user_id,
        }
        return self.post(
            self.ENDPOINTS["cdp_capture"],
            json_body=payload,
            params={"ip": "1", "_": str(int(time.time() * 1000))},
        )

    def get_video_detail(self, slug: str) -> dict[str, Any]:
        return self.graphql(
            "TenantVideoDetail",
            {
                "tenantId": self.site.tenant_id,
                "slug": slug,
                "raise403": True,
            },
            referer=f"{self.site.base_url}/home/videos/{slug}",
        )

    def update_profile(self, profile_data: dict[str, Any]) -> dict[str, Any]:
        """Сохранение профиля — перехватите mutation при нажатии Save в UI."""
        return self.graphql(
            "updateMyTenantUserProfile",
            {"tenantId": self.site.tenant_id, "input": profile_data},
            referer=f"{self.site.base_url}/home/profile?editing=true",
        )

    def daily_routine(self) -> None:
        """Ежедневная активность: ping, видео, статьи, page views."""
        logger.info("=== daily_routine для %s ===", self.account.email)
        self.ping()

        for slug in self.config.bot.daily_video_slugs:
            if not slug:
                continue
            detail = self.get_video_detail(slug)
            video = (detail.get("data") or {}).get("tenantVideo") or {}
            vid = video.get("id", slug)
            title = video.get("title", "")
            self.watch_video(vid, video_slug=slug, video_name=title)
            logger.info("Видео отмечено просмотренным: %s", slug)

        for slug in self.config.bot.daily_article_slugs:
            self.read_article(slug, article_slug=slug)
            logger.info("Статья/page_view: %s", slug)

        self.graphql("getMyNotificationUnreadCounts", referer=self.site.base_url)


# Экспорт для README / интерактивного использования
__all__ = ["ArcAPIClient", "CaptchaDetectedError", "export_curl_to_python", "SessionContext"]
