"""
Загрузка аккаунтов из текстовых файлов data/mail.txt и data/proxies.txt.

Форматы (по одной записи на строку, строки сопоставляются по номеру):

mail.txt:
  email:password
  email;password
  email password   (пробел/таб)

proxies.txt:
  http://user:pass@host:port
  socks5://user:pass@host:port
  host:port:user:pass
  user:pass@host:port

Пустые строки и строки, начинающиеся с #, игнорируются.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

logger = logging.getLogger(__name__)

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _read_nonempty_lines(path: Path) -> list[str]:
    if not path.exists():
        return []
    lines: list[str] = []
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            lines.append(line)
    return lines


def parse_mail_line(line: str) -> tuple[str, str] | None:
    """email + IMAP-пароль из одной строки."""
    line = line.strip()
    if not line:
        return None

    for sep in (":", ";", "|", "\t"):
        if sep in line:
            email, password = line.split(sep, 1)
            email, password = email.strip(), password.strip()
            if email and password:
                return email, password

    parts = line.split(None, 1)
    if len(parts) == 2:
        email, password = parts[0].strip(), parts[1].strip()
        if email and password:
            return email, password

    logger.warning("Не разобрана строка mail.txt: %s", line[:80])
    return None


def parse_proxy_line(line: str) -> str | None:
    """Нормализует прокси в URL для curl_cffi."""
    line = line.strip()
    if not line:
        return None

    if line.startswith(("http://", "https://", "socks5://", "socks4://")):
        return line

    if "@" in line and "://" not in line:
        return f"http://{line}"

    # host:port:user:pass
    parts = line.split(":")
    if len(parts) >= 4:
        host, port = parts[0], parts[1]
        user = ":".join(parts[2:-1]) if len(parts) > 4 else parts[2]
        password = parts[-1]
        return f"http://{user}:{password}@{host}:{port}"

    logger.warning("Не разобрана строка proxies.txt: %s", line[:80])
    return None


def load_mail_entries(mail_path: Path) -> list[tuple[str, str]]:
    entries: list[tuple[str, str]] = []
    for line in _read_nonempty_lines(mail_path):
        parsed = parse_mail_line(line)
        if not parsed:
            continue
        email, password = parsed
        if not _EMAIL_RE.match(email):
            logger.warning("Пропуск: некорректный email %s", email)
            continue
        entries.append((email.lower(), password))
    return entries


def load_proxy_entries(proxies_path: Path) -> list[str]:
    proxies: list[str] = []
    for line in _read_nonempty_lines(proxies_path):
        url = parse_proxy_line(line)
        if url:
            proxies.append(url)
    return proxies


def pair_mail_and_proxies(
    mail_path: Path,
    proxies_path: Path,
) -> list[dict[str, str]]:
    """
    Сопоставление по индексу строки: 1-я почта → 1-й прокси и т.д.
    Если proxies.txt короче — прокси только у первых N аккаунтов.
    Если длиннее — лишние прокси игнорируются.
    """
    if not mail_path.exists():
        return []

    mails = load_mail_entries(mail_path)
    if not mails:
        logger.info("Файл %s пуст или не содержит валидных строк", mail_path)
        return []

    proxies = load_proxy_entries(proxies_path) if proxies_path.exists() else []
    if proxies_path.exists() and not proxies:
        logger.warning("Файл %s есть, но валидных прокси не найдено", proxies_path)

    if proxies and len(proxies) != len(mails):
        logger.warning(
            "mail.txt: %s строк, proxies.txt: %s строк — сопоставление по min(индекс)",
            len(mails),
            len(proxies),
        )

    accounts: list[dict[str, str]] = []
    for i, (email, password) in enumerate(mails):
        row: dict[str, str] = {"email": email, "email_password": password}
        if i < len(proxies):
            row["proxy"] = proxies[i]
        accounts.append(row)

    logger.info(
        "Из %s + %s: %s аккаунтов (%s с прокси)",
        mail_path.name,
        proxies_path.name if proxies_path.exists() else "—",
        len(accounts),
        sum(1 for a in accounts if a.get("proxy")),
    )
    return accounts
