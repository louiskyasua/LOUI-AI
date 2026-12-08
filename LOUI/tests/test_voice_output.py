"""Tests for optional text-to-speech output."""

import pytest

from app.voice.output import speak_text


class FakeSpeechEngine:
    def __init__(self):
        self.spoken = []
        self.waited = False
        self.stopped = False
        self.properties = {}
        self.voices = [type("Voice", (), {"id": "male-david", "name": "Microsoft David Desktop", "gender": "male"})()]

    def getProperty(self, name):
        return self.voices if name == "voices" else self.properties.get(name)

    def setProperty(self, name, value):
        self.properties[name] = value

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



def test_speak_text_selects_calm_adult_male_voice():
    engine = FakeSpeechEngine()

    speak_text("Hello", engine_factory=lambda: engine)

    assert engine.properties["voice"] == "male-david"
    assert engine.properties["rate"] == 165
    assert engine.properties["volume"] == 0.95


def test_speak_text_refuses_to_guess_when_no_male_voice_is_available():
    engine = FakeSpeechEngine()
    engine.voices = [type("Voice", (), {"id": "voice-1", "name": "Unknown voice", "gender": "female"})()]

    with pytest.raises(RuntimeError, match="No identifiable adult male voice"):
        speak_text("Hello", engine_factory=lambda: engine)

def test_speak_text_splits_sentences_for_natural_pauses(monkeypatch):
    import app.voice.output as output

    monkeypatch.setattr(output.time, "sleep", lambda _seconds: None)
    engine = FakeSpeechEngine()

    speak_text("Hello there. How are you? I am LOUI.", engine_factory=lambda: engine)

    assert engine.spoken == ["Hello there.", "How are you?", "I am LOUI."]
    assert engine.waited
