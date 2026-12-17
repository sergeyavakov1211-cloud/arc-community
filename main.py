#!/usr/bin/env python3
"""
Точка входа с 3 режимами:
  1) generate — генерация/обновление БД
  2) run      — запуск с первого модуля
  3) drop     — продолжение с последнего модуля
"""
from __future__ import annotations

import logging
import random
import sys
import time

import argparse

from bot import Bot
from browser_login import BrowserLoginManager
from config import load_config, load_env_only
from crypto import FieldCrypto
from database import get_store
from utils.logging_setup import setup_logging

logger = logging.getLogger(__name__)


def _ask_mode() -> str:
    print("\nРежим работы:")
    print("  1) generate  — генерация/обновление БД")
    print("  2) run       — запуск с первого модуля")
    print("  3) drop      — запуск дропа (с последнего модуля)")
    print("  4) browser   — browser-only login (cookies -> БД)")
    try:
        raw = input("Выберите режим [1/2/3/4] (по умолчанию 2): ").strip() or "2"
    except EOFError:
        # При запуске из фона stdin может быть недоступен.
        raw = "2"
    return {"1": "generate", "2": "run", "3": "drop", "4": "browser"}.get(raw, "run")


def _parse_mode_from_args() -> str | None:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument(
        "--mode",
        choices=["generate", "run", "drop", "browser"],
        default=None,
        help="Режим работы.",
    )
    try:
        ns, _unknown = parser.parse_known_args()
        return ns.mode
    except SystemExit:
        return None


def _run_generate_mode() -> int:
    env = load_env_only()
    setup_logging(env.log_level, env.log_file)
    config = load_config()
    store = get_store(env.database_path, crypto=config.crypto)
    logger.info(
        "Режим generate: БД готова, активных профилей=%s, путь=%s",
        store.count_profiles(enabled_only=True),
        env.database_path,
    )
    return 0


def _run_bot_mode(*, resume_from_last: bool) -> int:
    config = load_config()
    setup_logging(config.env.log_level, config.env.log_file)

    run = config.bot.run
    accounts = config.accounts
    logger.info("Запуск %s профил(ей) из БД %s", len(accounts), config.env.database_path)

    for i, account in enumerate(accounts):
        if i > 0:
            pause = random.uniform(
                config.bot.delays.between_accounts_min,
                config.bot.delays.between_accounts_max,
            )
            logger.info("Пауза между аккаунтами: %.0f с", pause)
            time.sleep(pause)

        bot = Bot(config, account)
        try:
            bot.run_session(
                register=run.register,
                profile=run.fill_profile,
                engage=run.engage,
                daily=run.daily,
                video_slug=run.video_slug,
                resume_from_last=resume_from_last,
            )
        except Exception as exc:
            logger.exception("Ошибка для %s: %s", account.email, exc)

    return 0


def _run_browser_mode() -> int:
    config = load_config()
    setup_logging(config.env.log_level, config.env.log_file)
    manager = BrowserLoginManager(config)
    for account in config.accounts:
        try:
            result = manager.login_account(account)
            if not result.ok:
                logger.error("Browser login не удался для %s: %s", account.email, result.reason)
        except Exception as exc:
            logger.exception("Browser login ошибка для %s: %s", account.email, exc)
    return 0


def main() -> int:
    mode = _parse_mode_from_args() or (  # CLI takes precedence
        _ask_mode() if sys.stdin.isatty() else "run"  # avoid EOF in background
    )
    if mode == "generate":
        return _run_generate_mode()
    if mode == "drop":
        return _run_bot_mode(resume_from_last=True)
    if mode == "browser":
        return _run_browser_mode()
    return _run_bot_mode(resume_from_last=False)


if __name__ == "__main__":
    sys.exit(main())
