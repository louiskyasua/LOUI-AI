"""Optional text-to-speech output for LOUI."""

from __future__ import annotations

from collections.abc import Callable
from threading import Event
from typing import Any


def speak_text(
    text: str,
    *,
    engine_factory: Callable[[], Any] | None = None,
    stop_event: Event | None = None,
) -> None:
    """Speak text and optionally allow a caller to interrupt playback."""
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
        # pyttsx3's external-loop mode lets us poll the stop event frequently.
        if stop_event is not None and all(
            callable(getattr(engine, name, None))
            for name in ("startLoop", "iterate", "isBusy", "endLoop")
        ):
            engine.startLoop(False)
            try:
                while engine.isBusy() and not stop_event.is_set():
                    engine.iterate()
                    stop_event.wait(0.01)
            finally:
                engine.stop()
                engine.endLoop()
        else:
            engine.runAndWait()
    finally:
        stop = getattr(engine, "stop", None)
        if callable(stop):
            stop()
