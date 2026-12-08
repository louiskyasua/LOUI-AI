"""Append-only redacted security and automation audit logger."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.security.redaction import redact_mapping, redact_secrets


class AuditLogger:
    """Writes structured JSONL audit records with automatic credential redaction."""

    def __init__(
        self,
        logs_dir: Path,
        filename: str = "security_audit.jsonl",
        secret_provider: Callable[[], Iterable[str]] | None = None,
    ) -> None:
        logs_dir.mkdir(parents=True, exist_ok=True)
        self._path = logs_dir / filename
        self._secret_provider = secret_provider
        self._lock = threading.Lock()

    @property
    def path(self) -> Path:
        return self._path

    def record(
        self,
        event_type: str,
        actor: str,
        outcome: str,
        tier: str = "",
        details: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Append a redacted JSON audit entry and return the sanitized record."""
        extra = tuple(self._secret_provider()) if self._secret_provider else ()
        sanitized_details = redact_mapping(dict(details or {}), extra_secrets=extra)
        entry = {
            "timestamp": datetime.now(UTC).isoformat(),
            "event_type": redact_secrets(event_type, extra_secrets=extra),
            "actor": redact_secrets(actor, extra_secrets=extra),
            "outcome": redact_secrets(outcome, extra_secrets=extra),
            "tier": tier,
            "details": sanitized_details,
        }
        line = json.dumps(entry, ensure_ascii=False)
        with self._lock:
            with self._path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        return entry
