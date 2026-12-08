"""Opt-in, local Vosk wake-word and command listener for LOUI.

The microphone is opened only while the user enables the listener in the UI.
Audio is processed locally and is not recorded or uploaded.
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

WAKE_WORDS = frozenset({"loui", "louis"})


def contains_wake_word(recognized_text: str) -> bool:
    """Match LOUI as a complete spoken word, not as part of another word."""
    words = {
        token.strip(".,!?;:").casefold()
        for token in recognized_text.split()
    }
    return bool(words & WAKE_WORDS)


def default_model_path() -> Path:
    configured = os.environ.get("LOUI_VOSK_MODEL")
    if configured:
        return Path(configured).expanduser()
    return Path(__file__).resolve().parents[2] / "models" / "vosk-model-small-en-us-0.15"


class WakeWordListener:
    """Blocking microphone loop intended to run inside a QThread."""

    def __init__(self, model_path: str | Path | None = None) -> None:
        self.model_path = Path(model_path) if model_path else default_model_path()
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def listen(self, on_wake_word, on_command, on_error=None) -> None:
        """Listen until stopped; after the wake word, emit the next spoken command."""
        if not self.model_path.is_dir():
            raise FileNotFoundError(
                f"Vosk model not found at {self.model_path}. "
                "Install the small English Vosk model and set LOUI_VOSK_MODEL."
            )
        try:
            import sounddevice as sd
            from vosk import KaldiRecognizer, Model
        except ImportError as exc:
            raise RuntimeError(
                "Wake-word dependencies are missing. Install sounddevice and vosk."
            ) from exc

        model = Model(str(self.model_path))
        recognizer = KaldiRecognizer(model, 16000)
        self._stop.clear()
        awaiting_command = False
        try:
            with sd.RawInputStream(
                samplerate=16000,
                blocksize=8000,
                dtype="int16",
                channels=1,
            ) as stream:
                while not self._stop.is_set():
                    audio, overflowed = stream.read(4000)
                    if overflowed:
                        continue
                    if not recognizer.AcceptWaveform(bytes(audio)):
                        continue
                    result = json.loads(recognizer.Result())
                    transcript = result.get("text", "").strip()
                    if not transcript:
                        continue
                    if awaiting_command:
                        awaiting_command = False
                        recognizer.Reset()
                        on_command(transcript)
                    elif contains_wake_word(transcript):
                        awaiting_command = True
                        recognizer.Reset()
                        on_wake_word()
        except Exception as exc:
            if on_error is not None and not self._stop.is_set():
                on_error(exc)
            else:
                raise
