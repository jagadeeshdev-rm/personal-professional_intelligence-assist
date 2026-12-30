"""Fernet encryption for provider tokens. FERNET_KEY may hold several comma-separated keys:
the first encrypts, all decrypt (rotation)."""

import json

from cryptography.fernet import Fernet, MultiFernet
from django.conf import settings


def _fernet() -> MultiFernet:
    keys = [k.strip() for k in (settings.FERNET_KEY or "").split(",") if k.strip()]
    if not keys:
        raise RuntimeError("FERNET_KEY is not configured")
    return MultiFernet([Fernet(k.encode()) for k in keys])


def encrypt_json(data: dict) -> str:
    return _fernet().encrypt(json.dumps(data).encode()).decode()


def decrypt_json(blob: str) -> dict:
    if not blob:
        return {}
    return json.loads(_fernet().decrypt(blob.encode()).decode())
