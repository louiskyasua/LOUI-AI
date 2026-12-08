from app.memory.suggestions import suggest_memory_fact


def test_only_explicit_remember_requests_are_suggested():
    assert suggest_memory_fact("Remember that I prefer short instructions") == (
        "user-requested",
        "I prefer short instructions",
    )
    assert suggest_memory_fact("I prefer short instructions") is None


def test_sensitive_or_long_information_is_not_suggested():
    assert suggest_memory_fact("Remember my bank account number is 123") is None
    assert suggest_memory_fact("Remember " + "x" * 400) is None
