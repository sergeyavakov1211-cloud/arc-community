"""
SQLite: профили + сессии. Чувствительные поля шифруются через FieldCrypto.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterator

from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from crypto import FieldCrypto

logger = logging.getLogger(__name__)

UTC_NOW = lambda: datetime.now(timezone.utc).isoformat()

SENSITIVE_PROFILE_FIELDS = frozenset({"email_password", "proxy"})


class ProfileRecord(BaseModel):
    id: int | None = None
    email: str
    email_password: str
    first_name: str = ""
    last_name: str = ""
    position: str = ""
    company: str = ""
    linkedin_url: str = ""
    status: str = ""
    bio: str = ""
    location: str = ""
    avatar_url: str = ""
    arc_user_id: str = ""
    proxy: str | None = None
    enabled: bool = True
    notes: str = ""
    created_at: str | None = None
    updated_at: str | None = None


class SessionRecord(BaseModel):
    profile_id: int
    cookies: list[dict[str, Any]] = Field(default_factory=list)
    session_context: dict[str, Any] = Field(default_factory=dict)
    user_agent: str = ""
    updated_at: str | None = None


SCHEMA = """
CREATE TABLE IF NOT EXISTS profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL UNIQUE,
    email_password TEXT NOT NULL,
    first_name TEXT NOT NULL DEFAULT '',
    last_name TEXT NOT NULL DEFAULT '',
    position TEXT NOT NULL DEFAULT '',
    company TEXT NOT NULL DEFAULT '',
    linkedin_url TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT '',
    bio TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    avatar_url TEXT NOT NULL DEFAULT '',
    arc_user_id TEXT NOT NULL DEFAULT '',
    proxy TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    profile_id INTEGER PRIMARY KEY,
    cookies_json TEXT NOT NULL DEFAULT '[]',
    session_context_json TEXT NOT NULL DEFAULT '{}',
    user_agent TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    FOREIGN KEY (profile_id) REFERENCES profiles(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_profiles_enabled ON profiles(enabled);

CREATE TABLE IF NOT EXISTS run_state (
    profile_id INTEGER PRIMARY KEY,
    last_module TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    FOREIGN KEY (profile_id) REFERENCES profiles(id) ON DELETE CASCADE
);
"""


class ProfileStore:
    def __init__(self, db_path: str | Path, crypto: "FieldCrypto | None" = None) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.crypto = crypto

    def _enc(self, value: str | None) -> str | None:
        if self.crypto and value:
            return self.crypto.encrypt(value)
        return value

    def _dec(self, value: str | None) -> str | None:
        if self.crypto and value:
            return self.crypto.decrypt(value)
        return value

    def _enc_blob(self, text: str) -> str:
        if self.crypto:
            return self.crypto.encrypt_json(text)
        return text

    def _dec_blob(self, text: str) -> str:
        if self.crypto:
            return self.crypto.decrypt_json(text)
        return text

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_schema(self) -> None:
        with self._conn() as conn:
            conn.executescript(SCHEMA)

    def count_profiles(self, *, enabled_only: bool = False) -> int:
        sql = "SELECT COUNT(*) FROM profiles"
        if enabled_only:
            sql += " WHERE enabled = 1"
        with self._conn() as conn:
            return int(conn.execute(sql).fetchone()[0])

    def _row_to_profile(self, row: sqlite3.Row) -> ProfileRecord:
        return ProfileRecord(
            id=row["id"],
            email=row["email"],
            email_password=self._dec(row["email_password"]) or "",
            first_name=row["first_name"],
            last_name=row["last_name"],
            position=row["position"],
            company=row["company"],
            linkedin_url=row["linkedin_url"],
            status=row["status"],
            bio=row["bio"],
            location=row["location"],
            avatar_url=row["avatar_url"],
            arc_user_id=row["arc_user_id"],
            proxy=self._dec(row["proxy"]),
            enabled=bool(row["enabled"]),
            notes=row["notes"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def upsert_profile(self, profile: ProfileRecord) -> ProfileRecord:
        now = UTC_NOW()
        enc_pass = self._enc(profile.email_password) or ""
        enc_proxy = self._enc(profile.proxy) if profile.proxy else None

        with self._conn() as conn:
            if profile.id:
                conn.execute(
                    """
                    UPDATE profiles SET
                        email=?, email_password=?, first_name=?, last_name=?,
                        position=?, company=?, linkedin_url=?, status=?, bio=?,
                        location=?, avatar_url=?, arc_user_id=?, proxy=?, enabled=?,
                        notes=?, updated_at=?
                    WHERE id=?
                    """,
                    (
                        profile.email,
                        enc_pass,
                        profile.first_name,
                        profile.last_name,
                        profile.position,
                        profile.company,
                        profile.linkedin_url,
                        profile.status,
                        profile.bio,
                        profile.location,
                        profile.avatar_url,
                        profile.arc_user_id,
                        enc_proxy,
                        int(profile.enabled),
                        profile.notes,
                        now,
                        profile.id,
                    ),
                )
                profile.updated_at = now
                return profile

            cur = conn.execute(
                """
                INSERT INTO profiles (
                    email, email_password, first_name, last_name, position, company,
                    linkedin_url, status, bio, location, avatar_url, arc_user_id,
                    proxy, enabled, notes, created_at, updated_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    profile.email,
                    enc_pass,
                    profile.first_name,
                    profile.last_name,
                    profile.position,
                    profile.company,
                    profile.linkedin_url,
                    profile.status,
                    profile.bio,
                    profile.location,
                    profile.avatar_url,
                    profile.arc_user_id,
                    enc_proxy,
                    int(profile.enabled),
                    profile.notes,
                    now,
                    now,
                ),
            )
            profile.id = int(cur.lastrowid)
            profile.created_at = now
            profile.updated_at = now
            return profile

    def get_by_email(self, email: str) -> ProfileRecord | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM profiles WHERE email = ?", (email,)).fetchone()
        return self._row_to_profile(row) if row else None

    def get_by_id(self, profile_id: int) -> ProfileRecord | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM profiles WHERE id = ?", (profile_id,)).fetchone()
        return self._row_to_profile(row) if row else None

    def list_enabled(self) -> list[ProfileRecord]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM profiles WHERE enabled = 1 ORDER BY id"
            ).fetchall()
        return [self._row_to_profile(r) for r in rows]

    def update_profile_fields(self, profile_id: int, **fields: Any) -> None:
        allowed = {
            "first_name", "last_name", "position", "company", "linkedin_url",
            "status", "bio", "location", "avatar_url", "arc_user_id", "proxy",
            "enabled", "notes", "email_password",
        }
        updates = {k: v for k, v in fields.items() if k in allowed}
        if not updates:
            return
        if "email_password" in updates:
            updates["email_password"] = self._enc(str(updates["email_password"]))
        if "proxy" in updates and updates["proxy"]:
            updates["proxy"] = self._enc(str(updates["proxy"]))
        updates["updated_at"] = UTC_NOW()
        if "enabled" in updates:
            updates["enabled"] = int(bool(updates["enabled"]))
        cols = ", ".join(f"{k}=?" for k in updates)
        vals = list(updates.values()) + [profile_id]
        with self._conn() as conn:
            conn.execute(f"UPDATE profiles SET {cols} WHERE id = ?", vals)

    def save_session(
        self,
        profile_id: int,
        cookies: list[dict[str, Any]],
        session_context: dict[str, Any],
        user_agent: str = "",
        *,
        encrypt: bool = True,
    ) -> None:
        now = UTC_NOW()
        payload = json.dumps(cookies, ensure_ascii=False)
        ctx = json.dumps(session_context, ensure_ascii=False)
        if encrypt and self.crypto:
            payload = self._enc_blob(payload)
            ctx = self._enc_blob(ctx)
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO sessions (profile_id, cookies_json, session_context_json, user_agent, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(profile_id) DO UPDATE SET
                    cookies_json=excluded.cookies_json,
                    session_context_json=excluded.session_context_json,
                    user_agent=excluded.user_agent,
                    updated_at=excluded.updated_at
                """,
                (profile_id, payload, ctx, user_agent, now),
            )

    def load_session(self, profile_id: int) -> SessionRecord | None:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM sessions WHERE profile_id = ?", (profile_id,)
            ).fetchone()
        if not row:
            return None
        try:
            cookies = json.loads(self._dec_blob(row["cookies_json"]))
        except json.JSONDecodeError:
            cookies = []
        try:
            ctx = json.loads(self._dec_blob(row["session_context_json"]))
        except json.JSONDecodeError:
            ctx = {}
        return SessionRecord(
            profile_id=profile_id,
            cookies=cookies,
            session_context=ctx,
            user_agent=row["user_agent"] or "",
            updated_at=row["updated_at"],
        )

    def delete_session(self, profile_id: int) -> None:
        with self._conn() as conn:
            conn.execute("DELETE FROM sessions WHERE profile_id = ?", (profile_id,))

    def save_progress(self, profile_id: int, module_name: str) -> None:
        now = UTC_NOW()
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO run_state (profile_id, last_module, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(profile_id) DO UPDATE SET
                    last_module=excluded.last_module,
                    updated_at=excluded.updated_at
                """,
                (profile_id, module_name, now),
            )

    def load_progress(self, profile_id: int) -> str | None:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT last_module FROM run_state WHERE profile_id = ?",
                (profile_id,),
            ).fetchone()
        if not row:
            return None
        return (row["last_module"] or "").strip() or None

    def clear_progress(self, profile_id: int) -> None:
        with self._conn() as conn:
            conn.execute("DELETE FROM run_state WHERE profile_id = ?", (profile_id,))

    def import_accounts(self, accounts: list[dict[str, Any]]) -> int:
        count = 0
        for raw in accounts:
            email = raw.get("email")
            if not email:
                continue
            existing = self.get_by_email(email)
            profile = ProfileRecord(
                id=existing.id if existing else None,
                email=email,
                email_password=raw.get("email_password", existing.email_password if existing else ""),
                first_name=raw.get("first_name", existing.first_name if existing else ""),
                last_name=raw.get("last_name", existing.last_name if existing else ""),
                position=raw.get("position", existing.position if existing else ""),
                company=raw.get("company", existing.company if existing else ""),
                linkedin_url=raw.get("linkedin_url", existing.linkedin_url if existing else ""),
                status=raw.get("status", existing.status if existing else ""),
                bio=raw.get("bio", existing.bio if existing else ""),
                location=raw.get("location", existing.location if existing else "Belgrade, Serbia"),
                avatar_url=raw.get("avatar_url", existing.avatar_url if existing else ""),
                proxy=raw.get("proxy", existing.proxy if existing else None),
                enabled=raw.get("enabled", existing.enabled if existing else True),
                notes=raw.get("notes", existing.notes if existing else ""),
            )
            if not profile.email_password:
                logger.warning("Пропуск %s: нет email_password", email)
                continue
            self.upsert_profile(profile)
            count += 1
        logger.info("Импортировано/обновлено профилей: %s", count)
        return count

    def import_from_json_file(self, path: Path) -> int:
        if not path.exists():
            return 0
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and "accounts" in data:
            accounts = data["accounts"]
        elif isinstance(data, list):
            accounts = data
        else:
            accounts = []
        return self.import_accounts(accounts)

    def sync_from_json_if_exists(self, json_path: Path) -> int:
        if not json_path.exists():
            return 0
        n = self.import_from_json_file(json_path)
        if n:
            logger.info("Синхронизация профилей из %s: %s", json_path, n)
        return n

    def import_from_mail_and_proxies(
        self,
        mail_path: Path,
        proxies_path: Path,
    ) -> int:
        """Импорт/обновление из data/mail.txt + data/proxies.txt (по индексу строк)."""
        from data_loaders import pair_mail_and_proxies

        self.init_schema()
        rows = pair_mail_and_proxies(mail_path, proxies_path)
        if not rows:
            return 0
        return self.import_accounts(rows)

    def sync_from_txt_if_exists(
        self,
        mail_path: Path,
        proxies_path: Path,
    ) -> int:
        if not mail_path.exists():
            return 0
        n = self.import_from_mail_and_proxies(mail_path, proxies_path)
        if n:
            logger.info("Синхронизация из %s + %s: %s профилей", mail_path, proxies_path, n)
        return n

    def ensure_seeded(
        self,
        *,
        json_path: Path,
        yaml_accounts: list[dict[str, Any]],
        mail_path: Path | None = None,
        proxies_path: Path | None = None,
    ) -> None:
        self.init_schema()
        self.sync_from_json_if_exists(json_path)
        if mail_path:
            self.sync_from_txt_if_exists(mail_path, proxies_path or Path("data/proxies.txt"))
        if self.count_profiles() > 0:
            return
        if yaml_accounts:
            self.import_accounts(yaml_accounts)


_store: ProfileStore | None = None
_default_db_path = "data/arc.db"
_store_crypto: FieldCrypto | None = None


def get_store(
    db_path: str | Path | None = None,
    crypto: "FieldCrypto | None" = None,
) -> ProfileStore:
    global _store, _store_crypto
    path = Path(db_path or _default_db_path)
    if _store is None or _store.db_path.resolve() != path.resolve() or crypto is not _store_crypto:
        _store = ProfileStore(path, crypto=crypto)
        _store_crypto = crypto
    return _store
