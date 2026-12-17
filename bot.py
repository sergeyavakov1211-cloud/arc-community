"""
Основная логика бота: рандомизированные действия на community.arc.io.
"""
from __future__ import annotations

import logging
import random
import time
from typing import Callable

from api_client import ArcAPIClient, CaptchaDetectedError
from config import AccountConfig, Config

logger = logging.getLogger(__name__)


class Bot:
    def __init__(self, config: Config, account: AccountConfig) -> None:
        self.config = config
        self.account = account
        self.client = ArcAPIClient(config, account)

    def _maybe(self, probability: float) -> bool:
        return random.random() < probability

    def _delay(self) -> None:
        d = self.config.bot.delays
        time.sleep(random.uniform(d.min_seconds, d.max_seconds))

    def ensure_logged_in(self, *, register_if_needed: bool = False) -> None:
        if self.client.try_session_valid():
            return
        try:
            self.client.login()
        except Exception as exc:
            logger.warning("Login не удался (%s), пробуем регистрацию...", exc)
            if register_if_needed:
                self.client.register(randomize=True)
            else:
                raise

    def fill_profile(self, profile_data: dict | None = None) -> None:
        data = profile_data or {
            "firstName": self.account.first_name,
            "lastName": self.account.last_name,
            "position": self.account.position,
            "company": self.account.company,
            "linkedInUrl": self.account.linkedin_url,
        }
        self.client.update_profile(data)
        if self.account.profile_id:
            self.client.store.update_profile_fields(
                self.account.profile_id,
                first_name=data.get("firstName", self.account.first_name),
                last_name=data.get("lastName", self.account.last_name),
                position=data.get("position", self.account.position),
                company=data.get("company", self.account.company),
                linkedin_url=data.get("linkedInUrl", self.account.linkedin_url),
            )
        logger.info("Профиль обновлён для %s", self.account.email)

    def random_engagement(self, *, video_slug: str | None = None) -> None:
        """Лайки, комментарии, ответы с вероятностями из config."""
        prob = self.config.bot.probabilities
        templates = self.config.bot.comment_templates

        if video_slug:
            detail = self.client.get_video_detail(video_slug)
            video = (detail.get("data") or {}).get("tenantVideo") or {}
            comments_data = self.client.graphql(
                "GetComments",
                {
                    "tenantId": self.config.site.tenant_id,
                    "recordSlug": video_slug,
                    "recordType": "LVTenantVideo",
                    "sortBy": "POPULAR",
                    "skip": 0,
                    "limit": 10,
                },
            )
            comments = (comments_data.get("data") or {}).get("comments") or []

            if self._maybe(prob.watch_video):
                self.client.watch_video(
                    video.get("id", video_slug),
                    video_slug=video_slug,
                    video_name=video.get("title", ""),
                )

            for comment in comments[:3]:
                cid = comment.get("id")
                if not cid:
                    continue
                if self._maybe(prob.like):
                    self.client.like_post(cid)
                    logger.info("Лайк комментария %s", cid)
                self._delay()

            if self._maybe(prob.comment) and templates:
                text = random.choice(templates)
                self.client.comment_post(
                    video.get("id", ""),
                    text,
                    record_slug=video_slug,
                    record_type="LVTenantVideo",
                )
                logger.info("Комментарий к видео %s", video_slug)

        for uid in self.config.bot.target_user_ids:
            if self._maybe(prob.add_friend):
                self.client.add_friend(uid)
            self._delay()

    def handle_dm_auto_replies(self) -> None:
        prob = self.config.bot.probabilities
        templates = self.config.bot.dm_reply_templates
        if not self._maybe(prob.reply_dm) or not templates:
            return
        for uid in self.config.bot.target_user_ids:
            text = random.choice(templates)
            self.client.send_message(uid, text)
            self._delay()

    def run_daily(self) -> None:
        self.client.daily_routine()

    def run_session(
        self,
        *,
        register: bool = False,
        profile: bool = False,
        engage: bool = True,
        daily: bool = True,
        video_slug: str | None = None,
        resume_from_last: bool = False,
    ) -> None:
        modules: list[tuple[str, Callable[[], None]]] = []

        def module_login() -> None:
            if register:
                self.client.register(randomize=self.config.bot.registration.randomize_profile)
                return
            self.ensure_logged_in(register_if_needed=register)

        modules.append(("login", module_login))

        if profile:
            modules.append(("profile", self.fill_profile))
        if daily:
            modules.append(("daily", self.run_daily))
        if engage:
            def module_engage() -> None:
                slug = video_slug or (
                    self.config.bot.daily_video_slugs[0]
                    if self.config.bot.daily_video_slugs
                    else None
                )
                self.random_engagement(video_slug=slug)
                self.handle_dm_auto_replies()

            modules.append(
                (
                    "engage",
                    module_engage,
                )
            )

        start_idx = 0
        if resume_from_last and self.account.profile_id:
            last = self.client.store.load_progress(self.account.profile_id)
            if last:
                names = [n for n, _ in modules]
                if last in names:
                    start_idx = names.index(last)
                    logger.info("Drop-режим: продолжаем с модуля '%s' для %s", last, self.account.email)

        try:
            for name, fn in modules[start_idx:]:
                if self.account.profile_id:
                    self.client.store.save_progress(self.account.profile_id, name)
                fn()

            self.client.persist_session()
            if self.account.profile_id:
                self.client.store.clear_progress(self.account.profile_id)
            logger.info("Сессия завершена для %s", self.account.email)
        except CaptchaDetectedError:
            logger.error("Остановка из-за капчи для %s", self.account.email)
            raise
        finally:
            self.client.persist_session()
