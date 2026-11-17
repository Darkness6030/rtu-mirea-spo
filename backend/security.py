import hashlib
import os
from datetime import UTC, datetime
from typing import Any

from argon2 import PasswordHasher

type Actor = dict[str, Any]

HASHER = PasswordHasher()


def now():
    return datetime.now(UTC)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def key():
    value = os.environ.get("JWT_SECRET", "")
    if len(value.encode()) < 32:
        raise RuntimeError("JWT_SECRET must contain at least 32 bytes")
    return value
