"""
Конфигурация: .env + config.yaml + SQLite (с шифрованием).

Секреты:
  DB_ENCRYPTION_KEY  — Fernet-ключ для БД
  SERBIA_PROXY_URL   — резидентный прокси RS (http://user:pass@host:port)
  PROXY_PASSWORD     — если proxy строится из шаблона в yaml
"""
from __future__ import annotations

import os
from getpass import getpass
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from database import ProfileRecord
    from crypto import FieldCrypto

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


# --------------------------------------------------------------------------- IMAP
class ImapSettings(BaseModel):
    host: str = "imap.gmail.com"
    port: int = 993
    use_ssl: bool = True
    folder: str = "INBOX"


# --------------------------------------------------------------------------- Proxy (Сербия)
class ProxySettings(BaseModel):
    """
    Резидентный прокси Сербия.

    Вариант A — одна строка в .env:
      SERBIA_PROXY_URL=http://USER-country-rs-session-XXX:PASS@gate.host:10000

    Вариант B — шаблон (логин/пароль провайдера):
      username_template: "{username_base}-country-{country}-session-{session}"
    """

    enabled: bool = True
    scheme: str = "http"
    host: str = ""
    port: int = 10000
    username_template: str = "{username_base}-country-{country}-session-{session}"
    username_base: str = "user"
    password: str = ""
    password_env: str = "PROXY_PASSWORD"
    url: str = ""
    country: str = "RS"
    sticky_per_profile: bool = True


# --------------------------------------------------------------------------- CapSolver
class CaptchaSettings(BaseModel):
    """Авто-решение Cloudflare через CapSolver."""

    enabled: bool = True
    api_key: str = ""
    api_key_env: str = "CAPSOLVER_API_KEY"
    turnstile_site_key: str = ""
    website_url: str = ""
    header_name: str = "x-captcha-token"
    turnstile_task_type: str = "AntiTurnstileTaskProxyLess"
    challenge_task_type: str = "AntiCloudflareTask"
    prefer_cloudflare_challenge: bool = True
    poll_interval: float = 2.0
    max_wait_seconds: float = 120.0
    max_retries_per_request: int = 3
    metadata_action: str = ""


# --------------------------------------------------------------------------- HTTP / curl_cffi
class HttpSettings(BaseModel):
    impersonate: str = "chrome131"
    timeout: float = 60.0


# --------------------------------------------------------------------------- Шифрование БД
class EncryptionSettings(BaseModel):
    enabled: bool = True
    encrypt_sessions: bool = True


# --------------------------------------------------------------------------- Сербия (locale / fingerprint)
class SerbiaSettings(BaseModel):
    locale: str = "sr-RS"
    site_locale: str = "sr"
    timezone: str = "Europe/Belgrade"
    country_code: str = "RS"
    accept_language: str = "sr-RS,sr;q=0.9,en-US;q=0.8,en;q=0.7"
    sec_ch_ua: str = '"Google Chrome";v="131", "Chromium";v="131", "Not_A Brand";v="24"'


# --------------------------------------------------------------------------- Account
class AccountConfig(BaseModel):
    profile_id: int | None = None
    email: str
    email_password: str = Field(description="IMAP app password")
    first_name: str = ""
    last_name: str = ""
    position: str = ""
    company: str = ""
    linkedin_url: str = ""
    status: str = ""
    bio: str = ""
    location: str = "Belgrade, Serbia"
    avatar_url: str = ""
    arc_user_id: str = ""
    proxy: str | None = None
    enabled: bool = True


class DelaySettings(BaseModel):
    min_seconds: float = 0.5
    max_seconds: float = 3.0
    between_accounts_min: float = 30.0
    between_accounts_max: float = 120.0


class ProbabilitySettings(BaseModel):
    like: float = 0.7
    comment: float = 0.4
    reply: float = 0.25
    add_friend: float = 0.3
    reply_dm: float = 0.5
    watch_video: float = 0.9
    read_article: float = 0.8


class RunSettings(BaseModel):
    register: bool = False
    fill_profile: bool = False
    daily: bool = True
    engage: bool = True
    video_slug: str | None = None


class RegistrationSettings(BaseModel):
    randomize_profile: bool = True
    female_name_chance: float = 0.45
    save_to_database: bool = True


class BotSettings(BaseModel):
    run: RunSettings = Field(default_factory=RunSettings)
    registration: RegistrationSettings = Field(default_factory=RegistrationSettings)
    delays: DelaySettings = Field(default_factory=DelaySettings)
    probabilities: ProbabilitySettings = Field(default_factory=ProbabilitySettings)
    comment_templates: list[str] = Field(
        default_factory=lambda: [
            "Thanks for sharing!",
            "Great insights.",
            "Really helpful, appreciate it.",
        ]
    )
    dm_reply_templates: list[str] = Field(
        default_factory=lambda: [
            "Hi! Thanks for your message, I'll get back to you soon.",
            "Hello! Appreciate you reaching out.",
        ]
    )
    daily_video_slugs: list[str] = Field(default_factory=list)
    daily_article_slugs: list[str] = Field(default_factory=list)
    target_user_ids: list[str] = Field(default_factory=list)


class ArcSiteSettings(BaseModel):
    base_url: str = "https://community.arc.io"
    graphql_path: str = "/api/graphql"
    login_path: str = "/login"
    login_callback_path: str = "/login/callback"
    user_ping_path: str = "/api/user/ping"
    cdp_capture_url: str = "https://cdp.gradual-api.com/capture"
    tenant_id: str = "688b1c42d1f8bff20fcac7a4"
    tenant_slug: str = "arc"
    application: str = "gradual"
    cdp_api_key: str = __import__("os").getenv("CDP_API_KEY", "")
    return_to: str = "https://community.arc.io/home/profile"
    client_version: str = "Gradual - v3.94.0"
    locale: str = "sr"


class EnvSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    log_level: str = "INFO"
    log_file: str = "logs/arc_bot.log"
    config_yaml: str = "config.yaml"
    database_path: str = "data/arc.db"
    accounts_json: str = "data/accounts.json"
    mail_txt: str = "data/mail.txt"
    proxies_txt: str = "data/proxies.txt"

    db_encryption_key: str = ""
    serbia_proxy_url: str = ""
    global_proxy: str | None = None

    imap_host: str = "imap.gmail.com"
    imap_port: int = 993
    imap_folder: str = "INBOX"
    captcha_stop: bool = True
    capsolver_api_key: str = ""
    captcha_turnstile_site_key: str = ""
    captcha_website_url: str = ""
    captcha_header_name: str = ""
    captcha_metadata_action: str = ""
    captcha_max_retries_per_request: int | None = None
    captcha_poll_interval: float | None = None
    captcha_max_wait_seconds: float | None = None


class Config(BaseModel):
    env: EnvSettings
    imap: ImapSettings
    site: ArcSiteSettings
    proxy: ProxySettings
    http: HttpSettings
    encryption: EncryptionSettings
    serbia: SerbiaSettings
    captcha: CaptchaSettings
    accounts: list[AccountConfig]
    bot: BotSettings
    crypto: Any = None  # FieldCrypto, заполняется в load_config

    @field_validator("accounts")
    @classmethod
    def at_least_one_account(cls, v: list[AccountConfig]) -> list[AccountConfig]:
        if not [a for a in v if a.enabled]:
            raise ValueError(
                "Нет активных профилей. Заполните data/mail.txt (+ data/proxies.txt) "
                "или data/accounts.json"
            )
        return v


def load_env_only(env_path: str | None = None) -> EnvSettings:
    load_dotenv(env_path or ".env")
    return EnvSettings()


def profile_to_account(profile: "ProfileRecord") -> AccountConfig:
    return AccountConfig(
        profile_id=profile.id,
        email=profile.email,
        email_password=profile.email_password,
        first_name=profile.first_name,
        last_name=profile.last_name,
        position=profile.position,
        company=profile.company,
        linkedin_url=profile.linkedin_url,
        status=profile.status,
        bio=profile.bio,
        location=profile.location or "Belgrade, Serbia",
        avatar_url=profile.avatar_url,
        arc_user_id=profile.arc_user_id,
        proxy=profile.proxy,
        enabled=profile.enabled,
    )


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def _resolve_db_encryption_key(env: EnvSettings, encryption: EncryptionSettings) -> str:
    key = env.db_encryption_key or os.getenv("DB_ENCRYPTION_KEY", "")
    if key or not encryption.enabled:
        return key
    phrase = os.getenv("DB_ENCRYPTION_PASSPHRASE", "").strip()
    if not phrase:
        try:
            phrase = getpass("Введите пароль шифрования БД (скрыт): ").strip()
        except EOFError as exc:
            raise RuntimeError(
                "Не удалось прочитать пароль шифрования (stdin недоступен). "
                "Для неинтерактивного запуска задайте DB_ENCRYPTION_PASSPHRASE или DB_ENCRYPTION_KEY в .env."
            ) from exc
    if not phrase:
        return ""
    from crypto import derive_key_from_passphrase
    return derive_key_from_passphrase(phrase)


def load_config(env_path: str | None = None, yaml_path: str | None = None) -> Config:
    load_dotenv(env_path or ".env")
    env = EnvSettings()
    yaml_file = Path(yaml_path or env.config_yaml)
    raw = _load_yaml(yaml_file)

    from crypto import FieldCrypto
    from database import get_store

    encryption = EncryptionSettings(**raw.get("encryption", {}))
    key = _resolve_db_encryption_key(env, encryption)
    crypto = FieldCrypto.from_settings(enabled=encryption.enabled, key=key or None)

    imap_raw = raw.get("imap", {})
    imap = ImapSettings(
        host=os.getenv("IMAP_HOST", imap_raw.get("host", env.imap_host)),
        port=int(os.getenv("IMAP_PORT", imap_raw.get("port", env.imap_port))),
        use_ssl=imap_raw.get("use_ssl", True),
        folder=os.getenv("IMAP_FOLDER", imap_raw.get("folder", env.imap_folder)),
    )

    site_raw = raw.get("site", {})
    serbia_raw = raw.get("serbia", {})
    if serbia_raw.get("site_locale"):
        site_raw.setdefault("locale", serbia_raw["site_locale"])
    site = ArcSiteSettings(**site_raw)

    proxy = ProxySettings(**raw.get("proxy", {}))
    http = HttpSettings(**raw.get("http", {}))
    serbia = SerbiaSettings(**serbia_raw)
    bot = BotSettings(**raw.get("bot", {}))

    captcha_raw = dict(raw.get("captcha", {}))
    api_key = (
        os.getenv("CAPSOLVER_API_KEY", "")
        or env.capsolver_api_key
        or captcha_raw.pop("api_key", "")
    )
    # Позволяет управлять captcha.* через .env без правки yaml.
    if env.captcha_turnstile_site_key:
        captcha_raw["turnstile_site_key"] = env.captcha_turnstile_site_key
    if env.captcha_website_url:
        captcha_raw["website_url"] = env.captcha_website_url
    if env.captcha_header_name:
        captcha_raw["header_name"] = env.captcha_header_name
    if env.captcha_metadata_action:
        captcha_raw["metadata_action"] = env.captcha_metadata_action
    if env.captcha_max_retries_per_request is not None:
        captcha_raw["max_retries_per_request"] = env.captcha_max_retries_per_request
    if env.captcha_poll_interval is not None:
        captcha_raw["poll_interval"] = env.captcha_poll_interval
    if env.captcha_max_wait_seconds is not None:
        captcha_raw["max_wait_seconds"] = env.captcha_max_wait_seconds
    captcha = CaptchaSettings(api_key=api_key, **captcha_raw)
    if not captcha.website_url:
        captcha.website_url = f"{site.base_url.rstrip('/')}{site.login_path}"

    store = get_store(env.database_path, crypto=crypto)
    store.ensure_seeded(
        json_path=Path(env.accounts_json),
        yaml_accounts=raw.get("accounts", []),
        mail_path=Path(env.mail_txt),
        proxies_path=Path(env.proxies_txt),
    )
    profiles = store.list_enabled()
    accounts = [profile_to_account(p) for p in profiles]

    cfg = Config(
        env=env,
        imap=imap,
        site=site,
        proxy=proxy,
        http=http,
        encryption=encryption,
        serbia=serbia,
        captcha=captcha,
        accounts=accounts,
        bot=bot,
        crypto=crypto,
    )
    return cfg
