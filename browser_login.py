"""
Browser-only login для Arc: получает cookies и сохраняет в arc.db.
"""
from __future__ import annotations

import logging
import os
import uuid
from dataclasses import dataclass
from urllib.parse import urlparse

from config import AccountConfig, Config
from database import get_store
from email_verifier import EmailVerifier
from proxy_resolver import resolve_proxy_for_account

logger = logging.getLogger(__name__)

CF_TEXT_MARKERS = (
    "just a moment",
    "verify you are human",
    "verifying you are human",
    "checking your browser",
    "needs to review the security",
    "troubleshoot",
    "attention required",
)


@dataclass
class BrowserLoginResult:
    ok: bool
    reason: str = ""


def _playwright_proxy(proxy_url: str | None) -> dict[str, str] | None:
    if not proxy_url:
        return None
    u = urlparse(proxy_url)
    if not u.hostname:
        return None
    scheme = u.scheme or "http"
    result = {"server": f"{scheme}://{u.hostname}:{u.port or 80}"}
    if u.username:
        result["username"] = u.username
    if u.password:
        result["password"] = u.password
    return result


def _url_path(url: str) -> str:
    return (urlparse(url).path or "").rstrip("/") or "/"


def _has_visible_email_field(page: object) -> bool:
    for sel in ('input[type="email"]', 'input[name="email"]', 'input[autocomplete="email"]'):
        try:
            loc = page.locator(sel)
            if loc.count() > 0 and loc.first.is_visible():
                return True
        except Exception:
            continue
    return False


def _page_has_cloudflare_challenge(page: object) -> bool:
    """Страница CF verification / troubleshoot (не путать с обычным login)."""
    try:
        title = (page.title() or "").lower()
        if "just a moment" in title or "attention required" in title:
            return True
        body = page.locator("body").inner_text(timeout=4000)[:4000].lower()
        if any(m in body for m in CF_TEXT_MARKERS) and not _has_visible_email_field(page):
            return True
    except Exception:
        pass
    try:
        for frame in page.frames:
            url = (frame.url or "").lower()
            if "challenges.cloudflare.com" in url or "turnstile" in url:
                return True
    except Exception:
        pass
    return False


def _try_click_cloudflare_widget(page: object) -> bool:
    """Пробует кликнуть виджет CF/Turnstile (checkbox в iframe)."""
    clicked = False
    for sel in (
        'iframe[src*="challenges.cloudflare.com"]',
        'iframe[src*="turnstile"]',
        "iframe[title*='Cloudflare']",
        "iframe[title*='Widget']",
    ):
        try:
            fl = page.frame_locator(sel)
            fl.locator("body").click(timeout=3000)
            page.wait_for_timeout(1500)
            clicked = True
            logger.info("Browser login: клик по CF iframe %s", sel)
        except Exception:
            continue
    return clicked


def _wait_cloudflare_clearance(page: object, *, timeout_ms: int = 300_000) -> bool:
    """
    Ждёт, пока уйдёт Cloudflare verification/troubleshoot.
    Периодически пытается кликнуть виджет проверки.
    """
    elapsed = 0
    step = 3000
    last_log = -30_000
    while elapsed < timeout_ms:
        if _is_post_login_url(page.url or ""):
            return True
        if _has_visible_email_field(page) and not _page_has_cloudflare_challenge(page):
            logger.info("Browser login: Cloudflare пройден, форма login доступна")
            return True
        if elapsed - last_log >= 15_000:
            logger.info(
                "Browser login: ждём Cloudflare verification/troubleshoot... (%ss)",
                elapsed // 1000,
            )
            last_log = elapsed
            _try_click_cloudflare_widget(page)
        else:
            _try_click_cloudflare_widget(page)
        try:
            page.wait_for_timeout(step)
        except Exception as exc:
            if "closed" in str(exc).lower():
                return False
            raise
        elapsed += step
    return _has_visible_email_field(page) and not _page_has_cloudflare_challenge(page)


def _is_post_login_url(url: str) -> bool:
    """Уже залогинен — только по pathname, не по query (?returnTo=.../home)."""
    path = _url_path(url).lower()
    if path in ("/login", "/login/"):
        return False
    return path.startswith("/home") or path.startswith("/login/callback")


def _try_submit_login_form(page: object, email: str) -> bool:
    """Вводит email в видимое поле и отправляет форму."""
    email_selectors = [
        'input[type="email"]',
        'input[name="email"]',
        'input[autocomplete="email"]',
    ]
    button_selectors = [
        'button[type="submit"]',
        "button:has-text('Sign in')",
        "button:has-text('Continue')",
        "button:has-text('Log in')",
    ]

    field = None
    used_sel = ""
    for sel in email_selectors:
        try:
            loc = page.locator(sel)
            if loc.count() > 0 and loc.first.is_visible():
                field = loc.first
                used_sel = sel
                break
        except Exception:
            continue

    if field is None:
        logger.debug("Browser login: видимое поле email не найдено")
        return False

    try:
        field.click(timeout=5000)
        field.fill("", timeout=3000)
        field.fill(email, timeout=5000)
        value = field.input_value()
        if value.strip().lower() != email.strip().lower():
            logger.warning(
                "Browser login: email не вставился (ожидали %s, в поле %s)",
                email,
                value[:40],
            )
            return False
        logger.info("Browser login: email введён в %s", used_sel)
    except Exception as exc:
        logger.warning("Browser login: не удалось ввести email: %s", exc)
        return False

    for bsel in button_selectors:
        try:
            btn = page.locator(bsel)
            if btn.count() > 0 and btn.first.is_visible() and btn.first.is_enabled():
                btn.first.click(timeout=5000)
                logger.info("Browser login: клик %s", bsel)
                return True
        except Exception:
            continue

    try:
        field.press("Enter")
        logger.info("Browser login: отправка Enter")
        return True
    except Exception as exc:
        logger.warning("Browser login: Enter не сработал: %s", exc)
        return False


def _wait_visible_email_input(page: object, *, timeout_ms: int = 180_000) -> bool:
    selectors = [
        'input[type="email"]',
        'input[name="email"]',
        'input[autocomplete="email"]',
    ]
    try:
        page.wait_for_load_state("domcontentloaded", timeout=min(timeout_ms, 60_000))
    except Exception:
        pass

    per_sel = max(5000, timeout_ms // len(selectors))
    for sel in selectors:
        try:
            page.wait_for_selector(sel, state="visible", timeout=per_sel)
            logger.info("Browser login: поле email видно (%s)", sel)
            return True
        except Exception:
            continue
    return False


def _wait_cloudflare_then_submit(
    page: object,
    *,
    email: str,
    timeout_ms: int = 180_000,
) -> bool:
    """Ждёт форму после CF и реально отправляет email."""
    if _is_post_login_url(page.url or ""):
        logger.info("Browser login: уже на %s", _url_path(page.url or ""))
        return True

    cf_timeout = int(os.getenv("BROWSER_CF_TIMEOUT_MS", "300000"))
    if not _wait_cloudflare_clearance(page, timeout_ms=cf_timeout):
        logger.warning(
            "Browser login: Cloudflare verification/troubleshoot не прошёл за %ss",
            cf_timeout // 1000,
        )
        return False

    if not _wait_visible_email_input(page, timeout_ms=timeout_ms):
        logger.warning("Browser login: поле email так и не появилось")
        return False

    elapsed = 0
    step = 2000
    while elapsed < timeout_ms:
        if _is_post_login_url(page.url or ""):
            return True
        if _try_submit_login_form(page, email):
            page.wait_for_timeout(2000)
            return True
        page.wait_for_timeout(step)
        elapsed += step

    return False


class BrowserLoginManager:
    def __init__(self, config: Config) -> None:
        self.config = config
        self.store = get_store(config.env.database_path, crypto=config.crypto)
        self.email_verifier = EmailVerifier(config.imap)

    def login_account(self, account: AccountConfig) -> BrowserLoginResult:
        try:
            from playwright.sync_api import sync_playwright
        except Exception as exc:  # pragma: no cover
            return BrowserLoginResult(
                ok=False,
                reason=(
                    f"Playwright не установлен: {exc}. "
                    "Установите: py -3 -m pip install playwright && py -3 -m playwright install chromium"
                ),
            )

        proxy_url = resolve_proxy_for_account(self.config, account)
        base = self.config.site.base_url.rstrip("/")
        login_url = f"{base}/login?returnTo={base}/home"
        headless = os.getenv("BROWSER_HEADLESS", "0").strip() in {"1", "true", "yes"}

        logger.info("Browser login: %s (proxy=%s)", account.email, "да" if proxy_url else "нет")

        with sync_playwright() as p:
            launch_kwargs: dict = {
                "headless": headless,
                "proxy": _playwright_proxy(proxy_url),
                "ignore_default_args": ["--enable-automation"],
                "args": [
                    "--disable-blink-features=AutomationControlled",
                    "--no-first-run",
                    "--disable-infobars",
                ],
            }
            use_chrome = os.getenv("BROWSER_USE_CHROME", "1").strip() in {"1", "true", "yes"}
            if use_chrome:
                launch_kwargs["channel"] = "chrome"
            try:
                browser = p.chromium.launch(**launch_kwargs)
            except Exception as exc:
                if use_chrome and "channel" in launch_kwargs:
                    logger.warning("Chrome channel недоступен (%s), fallback на bundled Chromium", exc)
                    launch_kwargs.pop("channel", None)
                    browser = p.chromium.launch(**launch_kwargs)
                else:
                    raise
            context = browser.new_context(
                locale=self.config.serbia.locale,
                timezone_id=self.config.serbia.timezone,
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                ),
            )
            context.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', { get: () => undefined });"
            )
            page = context.new_page()
            try:
                page.goto(login_url, wait_until="domcontentloaded", timeout=60_000)
                logger.info("Browser login: открыта %s", page.url)

                submitted = _wait_cloudflare_then_submit(
                    page,
                    email=account.email,
                    timeout_ms=180_000,
                )
                if not submitted:
                    return BrowserLoginResult(
                        ok=False,
                        reason="не удалось ввести email / отправить форму (Cloudflare или нет поля)",
                    )

                if not _is_post_login_url(page.url or ""):
                    logger.info("Browser login: форма отправлена, ждём magic link по IMAP")
                    try:
                        auth = self.email_verifier.wait_for_auth(
                            account.email,
                            account.email_password,
                            timeout=240,
                        )
                    except TimeoutError as exc:
                        return BrowserLoginResult(ok=False, reason=str(exc))
                    if auth.magic_link:
                        logger.info("Browser login: открываем magic link из письма")
                        page.goto(auth.magic_link, wait_until="domcontentloaded", timeout=60_000)

                try:
                    page.wait_for_function(
                        """() => {
                            const p = location.pathname || '';
                            return p.startsWith('/home') || p.startsWith('/login/callback');
                        }""",
                        timeout=30_000,
                    )
                except Exception:
                    pass

                try:
                    cookies = context.cookies()
                except Exception as exc:
                    return BrowserLoginResult(ok=False, reason=f"не удалось получить cookies: {exc}")
                if not cookies:
                    return BrowserLoginResult(ok=False, reason="cookies пустые после browser login")

                session_context = {
                    "session_id": str(uuid.uuid4()),
                    "device_id": str(uuid.uuid4()),
                    "anonymous_id": str(uuid.uuid4()),
                    "authenticated": True,
                }
                if not account.profile_id:
                    return BrowserLoginResult(ok=False, reason="у аккаунта нет profile_id в БД")
                self.store.save_session(
                    account.profile_id,
                    cookies=cookies,
                    session_context=session_context,
                    user_agent=page.evaluate("() => navigator.userAgent"),
                    encrypt=self.config.encryption.encrypt_sessions,
                )
                logger.info("Browser login: cookies сохранены для %s", account.email)
                return BrowserLoginResult(ok=True)
            finally:
                try:
                    context.close()
                except Exception:
                    pass
                try:
                    browser.close()
                except Exception:
                    pass
