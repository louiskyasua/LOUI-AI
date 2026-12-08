"""Secret-redacting structured logging setup for Project LOUI."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from logging.handlers import RotatingFileHandler
from pathlib import Path

from app.security.redaction import redact_secrets


class RedactingFilter(logging.Filter):
    """Logging filter that scrubs credentials from log messages and args."""

    def __init__(self, secret_provider: Callable[[], Iterable[str]] | None = None) -> None:
        super().__init__()
        self._secret_provider = secret_provider

    def filter(self, record: logging.LogRecord) -> bool:
        extra_secrets = tuple(self._secret_provider()) if self._secret_provider else ()

        # Pre-format message so placeholders and args are both redacted safely.
        try:
            rendered = record.getMessage()
        except Exception:
            rendered = str(record.msg)

        record.msg = redact_secrets(rendered, extra_secrets=extra_secrets)
        record.args = ()

        if record.exc_text:
            record.exc_text = redact_secrets(record.exc_text, extra_secrets=extra_secrets)

        return True


def configure_logging(
    logs_dir: Path,
    level: str = "INFO",
    max_bytes: int = 5 * 1024 * 1024,
    backup_count: int = 5,
    redact: bool = True,
    secret_provider: Callable[[], Iterable[str]] | None = None,
    log_filename: str = "loui.log",
) -> logging.Logger:
    """Configure root 'loui' logger with rotating file + console handlers."""
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / log_filename

    logger = logging.getLogger("loui")
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logger.setLevel(numeric_level)
    logger.propagate = False

    # Avoid duplicate handlers if reconfigured during tests or reloads.
    for existing in list(logger.handlers):
        existing.close()
        logger.removeHandler(existing)

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = RotatingFileHandler(
        filename=log_path,
        maxBytes=max_bytes,
        backupCount=backup_count,
        encoding="utf-8",
    )
    file_handler.setLevel(numeric_level)
    file_handler.setFormatter(formatter)

    console_handler = logging.StreamHandler()
    console_handler.setLevel(numeric_level)
    console_handler.setFormatter(formatter)

    if redact:
        redacting_filter = RedactingFilter(secret_provider=secret_provider)
        file_handler.addFilter(redacting_filter)
        console_handler.addFilter(redacting_filter)

    logger.addHandler(file_handler)
    logger.addHandler(console_handler)
    return logger


def get_logger(name: str) -> logging.Logger:
    """Return a child logger under the 'loui' namespace."""
    if name == "loui" or name.startswith("loui."):
        return logging.getLogger(name)
    return logging.getLogger(f"loui.{name}")
