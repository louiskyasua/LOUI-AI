"""Optional text-to-speech output for LOUI."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any


def speak_text(
    text: str,
    *,
    engine_factory: Callable[[], Any] | None = None,
) -> None:
    """Speak text using pyttsx3; import and initialize audio only when requested."""
    message = text.strip()
    if not message:
        raise ValueError("There is no reply to speak.")

    if engine_factory is None:
        try:
            import pyttsx3
        except ImportError as exc:
            raise RuntimeError(
                "Voice output is unavailable. Install the project voice dependencies."
            ) from exc
        engine_factory = pyttsx3.init

    engine = engine_factory()
    try:
        engine.say(message)
        engine.runAndWait()
    finally:
        stop = getattr(engine, "stop", None)
        if callable(stop):
            stop()
