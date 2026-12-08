"""Optional text-to-speech output for LOUI."""

from __future__ import annotations

from collections.abc import Callable
import re
import time
from threading import Event
from typing import Any

# Prefer recognizable adult male Windows voices; never guess from voice order.
_MALE_VOICE_NAMES = ("david", "mark", "guy", "ryan", "james", "george", "male")
SPEECH_RATE = 165
SPEECH_VOLUME = 0.95


def _select_male_voice(engine: Any) -> None:
    """Select an identifiable male voice, failing clearly rather than guessing."""
    get_voices = getattr(engine, "getProperty", None)
    set_property = getattr(engine, "setProperty", None)
    if not callable(get_voices) or not callable(set_property):
        raise RuntimeError("LOUI needs an identifiable adult male text-to-speech voice.")

    voices = get_voices("voices") or []
    male_voices = []
    for voice in voices:
        gender = str(getattr(voice, "gender", "") or "").lower()
        name = str(getattr(voice, "name", "") or "").lower()
        voice_id = str(getattr(voice, "id", "") or "")
        is_male = gender in {"male", "masculine"} or any(token in name for token in _MALE_VOICE_NAMES)
        if is_male:
            preference = next(
                (index for index, token in enumerate(_MALE_VOICE_NAMES) if token in name),
                len(_MALE_VOICE_NAMES),
            )
            male_voices.append((preference, voice_id))

    if not male_voices:
        raise RuntimeError(
            "No identifiable adult male voice is installed. Add an English male voice "
            "in Windows Settings > Time & language > Speech, then restart LOUI."
        )

    male_voices.sort(key=lambda item: item[0])
    set_property("voice", male_voices[0][1])
    set_property("rate", SPEECH_RATE)
    set_property("volume", SPEECH_VOLUME)


def speak_text(
    text: str,
    *,
    engine_factory: Callable[[], Any] | None = None,
    stop_event: Event | None = None,
) -> None:
    """Speak in a calm, slower adult male voice; optionally allow interruption."""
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
    # Split at sentence and paragraph boundaries for a calmer speaking rhythm.
    segments = [part.strip() for part in re.split(r"(?<=[.!?])\s+|\n{2,}", message) if part.strip()]
    interruptible = stop_event is not None and all(
        callable(getattr(engine, name, None))
        for name in ("startLoop", "iterate", "isBusy", "endLoop")
    )
    try:
        _select_male_voice(engine)
        for index, segment in enumerate(segments):
            if index > 0 and stop_event is not None and stop_event.is_set():
                break
            engine.say(segment)
            if interruptible:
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
            if index < len(segments) - 1:
                if stop_event is not None:
                    if stop_event.wait(0.24):
                        break
                else:
                    time.sleep(0.24)
    finally:
        stop = getattr(engine, "stop", None)
        if callable(stop):
            stop()
