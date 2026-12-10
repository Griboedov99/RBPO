"""Пароли и токены сессий (D-01, D-04)."""

import hashlib
import os
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

SESSION_TTL_SECONDS = 8 * 60 * 60

# Параметры задаются централизованно; тесты выставляют более дешёвые значения.
_hasher = PasswordHasher(
    time_cost=int(os.getenv("REPAIRTRACK_ARGON2_TIME_COST", "3")),
    memory_cost=int(os.getenv("REPAIRTRACK_ARGON2_MEMORY_COST", "65536")),
    parallelism=int(os.getenv("REPAIRTRACK_ARGON2_PARALLELISM", "4")),
)
# Хеш случайного значения: проверка пароля для несуществующего логина стоит
# столько же, сколько для существующего (D-04, единый результат входа).
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def dummy_password_hash() -> str:
    return _DUMMY_HASH


def issue_token() -> str:
    """Непрозрачный токен сессии: 256 бит случайности."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """В базе хранится только SHA-256 от токена (D-01)."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
