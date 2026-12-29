"""Sensitive data masking for logs and API responses."""

from __future__ import annotations

import re
from typing import Any

PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # key-value secrets: password=xxx, api_key: xxx, Authorization: Bearer xxx
    (
        re.compile(
            r"(?i)\b(password|passwd|pwd|secret|api[_-]?key|access[_-]?key|token|authorization)\b(\s*[:=]\s*)([^\s,;\"']+)"
        ),
        r"\1\2***",
    ),
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]+"), "Bearer ***"),
    # Chinese resident id card (18 digits)
    (re.compile(r"(?<!\d)(\d{6})(\d{8})(\d{3})([\dXx])(?!\d)"), r"\1********\3\4"),
    # bank card (16-19 digits)
    (re.compile(r"(?<!\d)(\d{4})\d{8,11}(\d{4})(?!\d)"), r"\1********\2"),
    # mobile phone (CN)
    (re.compile(r"(?<!\d)(1[3-9]\d)\d{4}(\d{4})(?!\d)"), r"\1****\2"),
    # email
    (re.compile(r"([A-Za-z0-9._%+-]{1,2})([A-Za-z0-9._%+-]*)@([A-Za-z0-9.-]+\.[A-Za-z]{2,})"), r"\1***@\3"),
    # sk-xxx api keys
    (re.compile(r"\bsk-[A-Za-z0-9._\-]{8,}"), "sk-***"),
]

MASK_FIELDS = {
    "password",
    "passwd",
    "secret",
    "api_key",
    "apikey",
    "access_key",
    "access_key_secret",
    "authorization",
    "token",
    "id_number",
    "id_card",
    "phone",
    "mobile",
    "bank_card",
    "email",
}


def mask_text(text: str) -> str:
    if not text:
        return text
    result = text
    for pattern, repl in PATTERNS:
        result = pattern.sub(repl, result)
    return result


def mask_value(value: Any, *, depth: int = 0) -> Any:
    """Recursively mask dict/list structures by sensitive field name and text patterns."""
    if depth > 8:
        return value
    if isinstance(value, str):
        return mask_text(value)
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, val in value.items():
            if str(key).lower() in MASK_FIELDS and isinstance(val, str):
                out[key] = "***"
            else:
                out[key] = mask_value(val, depth=depth + 1)
        return out
    if isinstance(value, (list, tuple)):
        return [mask_value(v, depth=depth + 1) for v in value]
    return value
