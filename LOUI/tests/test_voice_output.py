"""Tests for optional text-to-speech output."""

import pytest

from app.voice.output import speak_text


class FakeSpeechEngine:
    def __init__(self):
        self.spoken = []
        self.waited = False
        self.stopped = False

    def say(self, text):
        self.spoken.append(text)

    def runAndWait(self):
        self.waited = True

    def stop(self):
        self.stopped = True


def test_speak_text_uses_injected_engine():
    engine = FakeSpeechEngine()

    speak_text("Hello from LOUI", engine_factory=lambda: engine)

    assert engine.spoken == ["Hello from LOUI"]
    assert engine.waited
    assert engine.stopped


def test_speak_text_rejects_empty_input():
    with pytest.raises(ValueError):
        speak_text("   ", engine_factory=FakeSpeechEngine)
