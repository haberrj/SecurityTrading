"""Small, independently testable deployment primitives. No app, DB or network dependencies."""

import hashlib
import os
from pathlib import Path

__version__ = "1.0.0"


def secret(name):
    file = os.getenv(name + "_FILE")
    return Path(file).read_text().strip() if file else os.getenv(name, "")


def environment():
    value = os.getenv("APP_ENV", "development")
    if value not in ("development", "staging", "production"):
        raise ValueError("Invalid APP_ENV")
    return value


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def included(name, subject, percent):
    """Stable cohorts across restarts without sharing account identifiers."""
    if not 0 <= percent <= 100:
        raise ValueError("Invalid rollout")
    return int(digest(name + subject)[:8], 16) % 100 < percent


def retry_delay(attempts, base=60, cap=3600):
    return min(cap, base * 2 ** min(10, max(0, attempts)))
