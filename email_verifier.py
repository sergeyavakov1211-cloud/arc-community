"""
IMAP: письмо Arc House «Sign in to Arc House» → кнопка class=link-button → href.

Реальный формат (HAR firstmail.ltdsignin.har):
  From: Arc Community <noreply@arc.network>
  Subject: Sign in to Arc House
  <a class="link-button" href="https://community.arc.io/l/6AmMXlNlLbh8">Sign in</a>
"""
from __future__ import annotations

import html as html_module
import logging
import re
import time
from dataclasses import dataclass
from typing import Callable
from urllib.parse import unquote

from imap_tools import AND, MailBox

from config import ImapSettings

logger = logging.getLogger(__name__)

# Письмо входа Arc House (из перехвата)
ARC_SIGN_IN_SUBJECT = "sign in to arc house"
ARC_FROM_MARKERS = ("noreply@arc.network", "arc community", "arc.network")

# Короткая magic-ссылка: https://community.arc.io/l/{code}
ARC_SHORT_LINK_RE = re.compile(
    r"https://community\.arc\.io/l/[A-Za-z0-9_-]+",
    re.IGNORECASE,
)

# Прямой callback (старый / редкий формат)
CALLBACK_URL_RE = re.compile(
    r"https://community\.arc\.io/login/callback\?[^\s\"'<>]+",
    re.IGNORECASE,
)

# Кнопка из письма Arc: class="link-button" + href
LINK_BUTTON_HREF_RES = [
    re.compile(
        r'<a\b[^>]*\blink-button\b[^>]*\bhref\s*=\s*["\']([^"\']+)["\']',
        re.IGNORECASE | re.DOTALL,
    ),
    re.compile(
        r'<a\b[^>]*\bhref\s*=\s*["\']([^"\']+)["\'][^>]*\blink-button\b',
        re.IGNORECASE | re.DOTALL,
    ),
]

# <a href="..."> ... Sign in ... </a> (в т.ч. с переносами строк внутри тега)
SIGN_IN_ANCHOR_RE = re.compile(
    r'<a\b[^>]*\bhref\s*=\s*["\']([^"\']+)["\'][^>]*>[\s\S]*?Sign\s*in[\s\S]*?</a>',
    re.IGNORECASE,
)

SIGN_IN_SUBJECT_KEYWORDS = (
    "sign in to arc house",
    "sign in",
    "sign-in",
    "magic link",
)
SIGN_IN_FROM_KEYWORDS = ARC_FROM_MARKERS + ("gradual", "noreply", "no-reply")

OTP_RE = re.compile(r"\b(\d{6,8})\b")


@dataclass
class EmailAuthResult:
    magic_link: str | None = None
    otp_code: str | None = None
    raw_subject: str | None = None
    link_source: str | None = None  # link_button | sign_in_anchor | short_link | callback | otp


class EmailVerifier:
    def __init__(self, imap: ImapSettings) -> None:
        self.imap = imap

    def _connect(self, email: str, password: str, *, folder: str | None = None) -> MailBox:
        mailbox = MailBox(self.imap.host, port=self.imap.port)
        mailbox.login(email, password, initial_folder=folder or self.imap.folder)
        return mailbox

    @staticmethod
    def _prepare_body(body: str) -> str:
        """HTML entities (&#x2F; → /) и нормализация."""
        if not body:
            return ""
        return html_module.unescape(body)

    @staticmethod
    def _normalize_url(url: str) -> str:
        url = html_module.unescape(url.strip())
        url = unquote(url)
        return url.rstrip(").,;\"'")

    @staticmethod
    def _is_arc_auth_url(url: str) -> bool:
        low = url.lower()
        if "unsubscribe" in low or "preferences" in low or "mailto:" in low:
            return False
        if "community.arc.io/l/" in low:
            return True
        if "community.arc.io" in low and ("callback" in low or "token" in low):
            return True
        if "community.arc.io" in low and "/login" in low:
            return True
        return False

    def extract_sign_in_link(self, body: str) -> tuple[str | None, str | None]:
        """
        Возвращает (url, source).
        Приоритет: link-button (Arc) → anchor Sign in → /l/ short link → callback.
        """
        body = self._prepare_body(body)
        if not body:
            return None, None

        # 1) Arc House: <a class="link-button" href="https://community.arc.io/l/...">Sign in</a>
        for pattern in LINK_BUTTON_HREF_RES:
            match = pattern.search(body)
            if match:
                url = self._normalize_url(match.group(1))
                if self._is_arc_auth_url(url):
                    return url, "link_button"

        # 2) Любая кнопка с текстом Sign in внутри </a>
        match = SIGN_IN_ANCHOR_RE.search(body)
        if match:
            url = self._normalize_url(match.group(1))
            if self._is_arc_auth_url(url):
                return url, "sign_in_anchor"

        # 3) Короткая ссылка /l/ (если href обрезан парсером)
        if re.search(r"sign\s*in|magic\s*link", body, re.IGNORECASE):
            short = ARC_SHORT_LINK_RE.search(body)
            if short:
                return self._normalize_url(short.group(0)), "short_link"

        # 4) Callback URL
        cb = CALLBACK_URL_RE.search(body)
        if cb:
            return self._normalize_url(cb.group(0)), "callback"

        return None, None

    def _is_arc_sign_in_mail(self, subject: str, from_addr: str) -> bool:
        subj = (subject or "").strip().lower()
        frm = (from_addr or "").lower()
        if ARC_SIGN_IN_SUBJECT in subj or subj == "sign in to arc house":
            return True
        if any(m in frm for m in ARC_FROM_MARKERS) and any(
            k in subj for k in SIGN_IN_SUBJECT_KEYWORDS
        ):
            return True
        return False

    def _looks_like_sign_in_mail(self, subject: str, from_addr: str, body: str) -> bool:
        if self._is_arc_sign_in_mail(subject, from_addr):
            return True
        prepared = self._prepare_body(body)
        link, _ = self.extract_sign_in_link(prepared)
        if link:
            return True
        subj = (subject or "").lower()
        frm = (from_addr or "").lower()
        if any(k in subj for k in SIGN_IN_SUBJECT_KEYWORDS):
            return any(k in frm for k in SIGN_IN_FROM_KEYWORDS)
        return False

    def _parse_body(self, body: str, subject: str | None) -> EmailAuthResult:
        link, source = self.extract_sign_in_link(body)
        if link:
            return EmailAuthResult(
                magic_link=link,
                raw_subject=subject,
                link_source=source,
            )

        otp_match = OTP_RE.search(self._prepare_body(body))
        if otp_match:
            return EmailAuthResult(
                otp_code=otp_match.group(1),
                raw_subject=subject,
                link_source="otp",
            )

        return EmailAuthResult(raw_subject=subject)

    def wait_for_auth(
        self,
        email: str,
        password: str,
        *,
        timeout: int = 180,
        poll_interval: int = 5,
        subject_contains: str | None = None,
        from_contains: str | None = None,
    ) -> EmailAuthResult:
        """
        Ждёт «Sign in to Arc House», кликает по ссылке кнопки (GET /l/... с редиректом).
        """
        deadline = time.time() + timeout
        seen_uids: set[str] = set()

        logger.info(
            "Ожидание письма «Sign in to Arc House» для %s (timeout=%ss)",
            email,
            timeout,
        )

        while time.time() < deadline:
            try:
                search_folders = []
                if self.imap.folder:
                    search_folders.append(self.imap.folder)
                search_folders.extend(["Spam", "Junk"])

                # Убираем дубликаты, сохраняя порядок
                uniq_folders: list[str] = []
                for f in search_folders:
                    if f and f not in uniq_folders:
                        uniq_folders.append(f)

                for folder in uniq_folders:
                    try:
                        with self._connect(email, password, folder=folder) as mailbox:
                            criteria_unseen = AND(seen=False)
                            criteria_seen = AND(seen=True)
                            if subject_contains:
                                criteria_unseen = AND(criteria_unseen, subject=subject_contains)
                                criteria_seen = AND(criteria_seen, subject=subject_contains)

                            for criteria in (criteria_unseen, criteria_seen):
                                for msg in mailbox.fetch(criteria, reverse=True, limit=20):
                                    uid = str(msg.uid)
                                    if uid in seen_uids:
                                        continue

                                    body = (msg.html or "") + "\n" + (msg.text or "")
                                    from_addr = str(msg.from_) if msg.from_ else ""

                                    if from_contains and from_contains.lower() not in from_addr.lower():
                                        continue

                                    if not self._looks_like_sign_in_mail(
                                        msg.subject or "", from_addr, body
                                    ):
                                        continue

                                    seen_uids.add(uid)
                                    result = self._parse_body(body, msg.subject)
                                    if result.magic_link or result.otp_code:
                                        result.raw_subject = msg.subject
                                        if result.magic_link:
                                            logger.info(
                                                "Кнопка Sign in: %s [%s] (письмо: %s)",
                                                result.magic_link,
                                                result.link_source,
                                                msg.subject,
                                            )
                                        else:
                                            logger.info("OTP в письме: %s", msg.subject)
                                        mailbox.flag(msg.uid, "\\Seen", True)
                                        return result
                    except Exception as folder_exc:
                        err = str(folder_exc).lower()
                        if "doesn't exist" in err or "mailbox doesn't exist" in err:
                            logger.debug("IMAP: папка %s недоступна, пропуск", folder)
                            continue
                        logger.warning("IMAP %s: %s", folder, folder_exc)
            except Exception as exc:
                logger.warning("IMAP ошибка: %s", exc)

            time.sleep(poll_interval)

        raise TimeoutError(
            f"Письмо «Sign in to Arc House» не пришло за {timeout}с на {email}. "
            "Проверьте IMAP / папку Spam."
        )

    def wait_for_message(
        self,
        email: str,
        password: str,
        predicate: Callable[[str, str], bool],
        timeout: int = 120,
        poll_interval: int = 5,
    ) -> tuple[str, str]:
        deadline = time.time() + timeout
        while time.time() < deadline:
            with self._connect(email, password) as mailbox:
                for msg in mailbox.fetch(AND(to=email, seen=False), reverse=True, limit=15):
                    body = (msg.html or "") + (msg.text or "")
                    if predicate(msg.subject or "", body):
                        return msg.subject or "", body
            time.sleep(poll_interval)
        raise TimeoutError("Письмо не найдено")
