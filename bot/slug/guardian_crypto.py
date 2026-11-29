# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
from typing import Tuple

from argon2 import PasswordHasher
from argon2 import exceptions as argon2_exc
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


_HASHER = PasswordHasher(
    time_cost=3,
    memory_cost=64 * 1024,
    parallelism=2,
    hash_len=32,
    salt_len=16,
)

_ENV_KEY = "GUARDIAN_KEY"


def _master_key() -> bytes:
    raw = os.getenv(_ENV_KEY)
    if not raw:
        raise RuntimeError(f"{_ENV_KEY} env var is missing — required for guardian TOTP encryption")
    try:
        key = base64.b64decode(raw, validate=True)
    except Exception as exc:
        raise RuntimeError(f"{_ENV_KEY} is not valid base64: {exc}")
    if len(key) != 32:
        raise RuntimeError(f"{_ENV_KEY} must decode to exactly 32 bytes (got {len(key)})")
    return key


def hash_password(plaintext: str) -> str:
    if not plaintext:
        raise ValueError("password may not be empty")
    return _HASHER.hash(plaintext)


def verify_password(plaintext: str, stored_hash: str) -> bool:
    if not plaintext or not stored_hash:
        return False
    try:
        return _HASHER.verify(stored_hash, plaintext)
    except (argon2_exc.VerifyMismatchError, argon2_exc.InvalidHashError):
        return False
    except Exception:
        return False


def needs_rehash(stored_hash: str) -> bool:
    try:
        return _HASHER.check_needs_rehash(stored_hash)
    except Exception:
        return False


def encrypt_totp(secret_b32: str) -> Tuple[bytes, bytes]:
    nonce = os.urandom(12)
    ct = AESGCM(_master_key()).encrypt(nonce, secret_b32.encode("ascii"), None)
    return ct, nonce


def decrypt_totp(ciphertext: bytes, nonce: bytes) -> str:
    return AESGCM(_master_key()).decrypt(bytes(nonce), bytes(ciphertext), None).decode("ascii")


def random_challenge_id() -> str:
    return base64.b32encode(secrets.token_bytes(5)).decode("ascii").rstrip("=").lower()


def random_totp_secret_b32() -> str:
    return base64.b32encode(os.urandom(20)).decode("ascii").rstrip("=")


def random_recovery_codes(count: int = 8) -> list[str]:
    out: list[str] = []
    for _ in range(count):
        chunk = secrets.token_hex(4).upper()
        out.append(f"{chunk[:4]}-{chunk[4:]}")
    return out


def hash_recovery_code(code: str) -> str:
    normalized = code.replace("-", "").replace(" ", "").lower()
    return hashlib.sha256(normalized.encode("ascii")).hexdigest()


def verify_recovery_code(code: str, stored_hashes: list[str]) -> tuple[bool, list[str]]:
    if not stored_hashes:
        return False, []
    candidate = hash_recovery_code(code)
    matched = False
    remaining: list[str] = []
    for h in stored_hashes:
        if not matched and hmac.compare_digest(h, candidate):
            matched = True
            continue
        remaining.append(h)
    return matched, remaining


def looks_like_totp(s: str) -> bool:
    s = s.strip()
    return len(s) == 6 and s.isdigit()


def looks_like_recovery_code(s: str) -> bool:
    cleaned = s.strip().replace("-", "").replace(" ", "")
    return len(cleaned) == 8 and all(c in "0123456789ABCDEFabcdef" for c in cleaned)


__all__ = (
    "hash_password",
    "verify_password",
    "needs_rehash",
    "encrypt_totp",
    "decrypt_totp",
    "random_challenge_id",
    "random_totp_secret_b32",
    "random_recovery_codes",
    "hash_recovery_code",
    "verify_recovery_code",
    "looks_like_totp",
    "looks_like_recovery_code",
)
