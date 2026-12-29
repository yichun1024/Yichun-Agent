"""Password hashing, JWT tokens and AES-GCM secret encryption."""

from __future__ import annotations

import base64
import hashlib
import os
from datetime import UTC, datetime, timedelta
from typing import Any

import bcrypt
import jwt
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from gogo_travel.core.errors import AppError

ALGORITHM = "HS256"


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8")[:72], bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    if not password_hash:
        return False
    try:
        return bcrypt.checkpw(password.encode("utf-8")[:72], password_hash.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def create_access_token(
    subject: str,
    *,
    role: str = "USER",
    secret: str,
    expires_minutes: int = 60 * 24,
    extra: dict[str, Any] | None = None,
) -> str:
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": subject,
        "role": role,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=expires_minutes)).timestamp()),
        "jti": os.urandom(8).hex(),
    }
    if extra:
        payload.update(extra)
    return jwt.encode(payload, secret, algorithm=ALGORITHM)


def decode_access_token(token: str, *, secret: str) -> dict[str, Any]:
    try:
        payload = jwt.decode(token, secret, algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError as exc:
        raise AppError.unauthorized("登录已过期，请重新登录") from exc
    except jwt.InvalidTokenError as exc:
        raise AppError.unauthorized("无效的访问令牌") from exc
    if not payload.get("sub"):
        raise AppError.unauthorized("访问令牌缺少用户标识")
    return payload


def _derive_key(key: str) -> bytes:
    return hashlib.sha256(key.encode("utf-8")).digest()


def encrypt_secret(plaintext: str, *, key: str) -> str:
    nonce = os.urandom(12)
    ciphertext = AESGCM(_derive_key(key)).encrypt(nonce, plaintext.encode("utf-8"), None)
    return base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")


def decrypt_secret(token: str, *, key: str) -> str:
    try:
        raw = base64.urlsafe_b64decode(token.encode("ascii"))
        nonce, ciphertext = raw[:12], raw[12:]
        plaintext = AESGCM(_derive_key(key)).decrypt(nonce, ciphertext, None)
        return plaintext.decode("utf-8")
    except Exception as exc:  # noqa: BLE001
        raise AppError.bad_request("密钥解密失败") from exc
