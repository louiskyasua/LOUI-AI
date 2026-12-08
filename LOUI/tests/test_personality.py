from app.intelligence.personality import LOUI_PERSONALITY


def test_personality_is_consistent_and_provider_neutral():
    assert "You are LOUI" in LOUI_PERSONALITY
    assert "adult male assistant" in LOUI_PERSONALITY
    assert "local Ollama" in LOUI_PERSONALITY
    assert "Online AI" in LOUI_PERSONALITY


def test_personality_prioritizes_honesty_and_natural_speech():
    assert "Never claim a desktop action" in LOUI_PERSONALITY
    assert "conversational, not robotic" in LOUI_PERSONALITY
    assert "Ask one brief clarification" in LOUI_PERSONALITY
