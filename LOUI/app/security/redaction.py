"""Secret and credential redaction utilities for logs, errors, and audit trails."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

REDACTED_PLACEHOLDER = "[REDACTED]"

_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    # OpenAI / API keys (sk-..., sk-proj-..., sk-svcacct-..., etc.)
    re.compile(r"\bsk-(?:proj-|svcacct-|admin-)?[A-Za-z0-9_-]{16,}\b"),
    # Authorization Bearer tokens
    re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9._~+/=-]{12,}"),
    # Common key=value or key: value patterns for secrets
    re.compile(
        r"(?i)\b(OPENAI_API_KEY|API_KEY|SECRET_KEY|ACCESS_TOKEN|AUTH_TOKEN|PASSWORD|PASSWD)"
        r"(\s*[=:]\s*)([\"']?)([^\s\"',;}{]{6,})\3"
    ),
    # URL query parameter credentials
    re.compile(r"(?i)([?&](?:api_key|key|token|secret|access_token)=)([^&\s]+)"),
)


def mask_secret(value: str | None, visible_tail: int = 4) -> str:
    """Return a safe masked preview of a secret without exposing its contents."""
    if not value:
        return "<unset>"
    stripped = value.strip()
    if len(stripped) <= visible_tail + 4:
        return REDACTED_PLACEHOLDER
    return f"***{stripped[-visible_tail:]}"


def redact_secrets(text: str, extra_secrets: Iterable[str] | None = None) -> str:
    """Scrub known secret patterns and explicit runtime secret values from text."""
    if not text:
        return text

    sanitized = text

    if extra_secrets:
        for secret in sorted((s for s in extra_secrets if s and len(s) >= 6), key=len, reverse=True):
            if secret in sanitized:
                sanitized = sanitized.replace(secret, REDACTED_PLACEHOLDER)

    sanitized = _SECRET_PATTERNS[0].sub(REDACTED_PLACEHOLDER, sanitized)
    sanitized = _SECRET_PATTERNS[1].sub(rf"\1{REDACTED_PLACEHOLDER}", sanitized)
    sanitized = _SECRET_PATTERNS[2].sub(rf"\1\2\3{REDACTED_PLACEHOLDER}\3", sanitized)
    sanitized = _SECRET_PATTERNS[3].sub(rf"\1{REDACTED_PLACEHOLDER}", sanitized)
    return sanitized


def redact_mapping(value: Any, extra_secrets: Iterable[str] | None = None) -> Any:
    """Recursively redact strings and secret-named dictionary entries inside structured data."""
    if isinstance(value, str):
        return redact_secrets(value, extra_secrets=extra_secrets)

    if isinstance(value, Mapping):
        cleaned: dict[Any, Any] = {}
        for k, v in value.items():
            key_lower = str(k).lower()
            if any(token in key_lower for token in ("api_key", "secret", "password", "token", "authorization")):
                cleaned[k] = REDACTED_PLACEHOLDER if v else v
            else:
                cleaned[k] = redact_mapping(v, extra_secrets=extra_secrets)
        return cleaned

    if isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray)):
        return [redact_mapping(item, extra_secrets=extra_secrets) for item in value]

    return value
