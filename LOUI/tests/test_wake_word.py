"""Tests for local wake-word phrase matching."""

from app.voice.wake_word import contains_wake_word, default_model_path


def test_matches_loui_as_a_complete_word():
    assert contains_wake_word("hey loui")
    assert contains_wake_word("LOUIS, are you there?")


def test_does_not_match_loui_inside_another_word():
    assert not contains_wake_word("louisville")
    assert not contains_wake_word("hello")


def test_default_model_path_is_inside_project_models_directory():
    assert default_model_path().name == "vosk-model-small-en-us-0.15"
