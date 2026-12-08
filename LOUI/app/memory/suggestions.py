"""Conservative, opt-in memory suggestions from explicit user requests."""

from __future__ import annotations

import re

# Never suggest saving information that could be sensitive or used as a secret.
_SENSITIVE_TERMS = re.compile(
    r"\\b(password|passcode|pin|otp|one[- ]time code|bank account|account number|"
    r"card number|cvv|medical|diagnosis|medication|religion|political|"
    r"sexual orientation|ethnicity|race|home address)\\b",
    re.IGNORECASE,
)
_PREFIX = re.compile(
    r"^(?:please\\s+)?remember(?:\\s+that)?[,: ]+(.+)$",
    re.IGNORECASE | re.DOTALL,
)


def suggest_memory_fact(message: str) -> tuple[str, str] | None:
    """Return a reviewable suggestion only when the user explicitly says remember."""
    text = str(message).strip()
    match = _PREFIX.match(text)
    if not match:
        return None
    fact = re.sub(r"\\s+", " ", match.group(1)).strip(" .!?")
    if not fact or len(fact) > 300 or _SENSITIVE_TERMS.search(fact):
        return None
    return ("user-requested", fact)
