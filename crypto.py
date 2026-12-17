"""
Шифрование чувствительных полей в SQLite (Fernet).

Ключ в .env → DB_ENCRYPTION_KEY (сгенерировать: py -3 -c "from crypto import generate_key; print(generate_key())")
"""
from __future__ import annotations

import logging
import base64
import hashlib
from typing import TYPE_CHECKING

logger = logging.getLogger(__name__)

try:
    from cryptography.fernet import Fernet, InvalidToken
except ImportError:  # pragma: no cover
    Fernet = None  # type: ignore
    InvalidToken = Exception  # type: ignore

ENCRYPTED_PREFIX = "fernet:"


class FieldCrypto:
    """encrypt / decrypt для email_password, proxy, cookies."""

    def __init__(self, key: str | None, *, enabled: bool = True) -> None:
        self.enabled = enabled and bool(key)
        self._fernet: Fernet | None = None
        if not self.enabled:
            return
        if Fernet is None:
            raise ImportError("Установите cryptography: pip install cryptography")
        key_bytes = key.strip().encode() if isinstance(key, str) else key
        self._fernet = Fernet(key_bytes)
        logger.debug("Шифрование БД включено")

    @classmethod
    def from_settings(cls, *, enabled: bool, key: str | None) -> "FieldCrypto":
        if enabled and not key:
            logger.warning(
                "encryption.enabled=true, но DB_ENCRYPTION_KEY пуст — "
                "данные сохраняются без шифрования"
            )
            return cls(None, enabled=False)
        return cls(key, enabled=enabled and bool(key))

    def encrypt(self, plaintext: str | None) -> str | None:
        if plaintext is None or plaintext == "":
            return plaintext
        if not self._fernet:
            return plaintext
        if plaintext.startswith(ENCRYPTED_PREFIX):
            return plaintext
        token = self._fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")
        return f"{ENCRYPTED_PREFIX}{token}"

    def decrypt(self, value: str | None) -> str | None:
        if value is None or value == "":
            return value
        if not self._fernet:
            return value
        if not value.startswith(ENCRYPTED_PREFIX):
            return value  # legacy plaintext
        token = value[len(ENCRYPTED_PREFIX) :].encode("ascii")
        try:
            return self._fernet.decrypt(token).decode("utf-8")
        except InvalidToken:
            logger.error("Не удалось расшифровать поле — проверьте DB_ENCRYPTION_KEY")
            raise

    def encrypt_json(self, text: str) -> str:
        return self.encrypt(text) or text

    def decrypt_json(self, text: str) -> str:
        return self.decrypt(text) or text


def generate_key() -> str:
    if Fernet is None:
        raise ImportError("pip install cryptography")
    return Fernet.generate_key().decode("ascii")


def derive_key_from_passphrase(passphrase: str) -> str:
    """
    Детерминированно строит Fernet-ключ из парольной фразы.
    Один и тот же passphrase -> один и тот же ключ.
    """
    raw = hashlib.sha256(passphrase.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(raw).decode("ascii")
