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



class InterruptibleFakeSpeechEngine(FakeSpeechEngine):
    def __init__(self):
        super().__init__()
        self.loop_started = False
        self.loop_ended = False

    def startLoop(self, use_driver_loop):
        self.loop_started = True

    def iterate(self):
        pass

    def isBusy(self):
        return True

    def endLoop(self):
        self.loop_ended = True


def test_speak_text_can_be_stopped_before_playback_continues():
    from threading import Event

    engine = InterruptibleFakeSpeechEngine()
    stop_event = Event()
    stop_event.set()

    speak_text(
        "This should stop",
        engine_factory=lambda: engine,
        stop_event=stop_event,
    )

    assert engine.spoken == ["This should stop"]
    assert engine.loop_started
    assert engine.loop_ended
    assert engine.stopped
