"""Assistant lifecycle state machine for Project LOUI."""

from __future__ import annotations

import threading
from enum import StrEnum

from app.core.events import EventBus, StateChangedEvent


class AssistantState(StrEnum):
    """Operational states of the LOUI assistant."""

    SLEEPING = "sleeping"
    LISTENING = "listening"
    THINKING = "thinking"
    AWAITING_CONFIRMATION = "awaiting_confirmation"
    ACTING = "acting"
    SPEAKING = "speaking"
    INTERRUPTED = "interrupted"
    ERROR = "error"


_ALLOWED_TRANSITIONS: dict[AssistantState, frozenset[AssistantState]] = {
    AssistantState.SLEEPING: frozenset({
        AssistantState.LISTENING,
        AssistantState.THINKING,
        AssistantState.ERROR,
    }),
    AssistantState.LISTENING: frozenset({
        AssistantState.SLEEPING,
        AssistantState.THINKING,
        AssistantState.INTERRUPTED,
        AssistantState.ERROR,
    }),
    AssistantState.THINKING: frozenset({
        AssistantState.SLEEPING,
        AssistantState.LISTENING,
        AssistantState.AWAITING_CONFIRMATION,
        AssistantState.ACTING,
        AssistantState.SPEAKING,
        AssistantState.INTERRUPTED,
        AssistantState.ERROR,
    }),
    AssistantState.AWAITING_CONFIRMATION: frozenset({
        AssistantState.ACTING,
        AssistantState.THINKING,
        AssistantState.SPEAKING,
        AssistantState.SLEEPING,
        AssistantState.INTERRUPTED,
        AssistantState.ERROR,
    }),
    AssistantState.ACTING: frozenset({
        AssistantState.THINKING,
        AssistantState.AWAITING_CONFIRMATION,
        AssistantState.SPEAKING,
        AssistantState.SLEEPING,
        AssistantState.INTERRUPTED,
        AssistantState.ERROR,
    }),
    AssistantState.SPEAKING: frozenset({
        AssistantState.SLEEPING,
        AssistantState.LISTENING,
        AssistantState.INTERRUPTED,
        AssistantState.ERROR,
    }),
    AssistantState.INTERRUPTED: frozenset({
        AssistantState.LISTENING,
        AssistantState.THINKING,
        AssistantState.SLEEPING,
        AssistantState.ERROR,
    }),
    AssistantState.ERROR: frozenset({
        AssistantState.SLEEPING,
        AssistantState.LISTENING,
    }),
}


class InvalidStateTransitionError(RuntimeError):
    """Raised when attempting an illegal assistant state transition."""


class StateMachine:
    """Thread-safe assistant state machine emitting StateChangedEvent notifications."""

    def __init__(
        self,
        event_bus: EventBus | None = None,
        initial_state: AssistantState = AssistantState.SLEEPING,
    ) -> None:
        self._event_bus = event_bus
        self._state = initial_state
        self._lock = threading.RLock()

    @property
    def state(self) -> AssistantState:
        with self._lock:
            return self._state

    def can_transition(self, target: AssistantState) -> bool:
        with self._lock:
            if target == self._state:
                return True
            return target in _ALLOWED_TRANSITIONS.get(self._state, frozenset())

    async def transition_to(self, target: AssistantState, reason: str = "") -> AssistantState:
        """Transition to `target` asynchronously and publish StateChangedEvent."""
        previous = self._apply_transition(target)
        if previous is not None and self._event_bus is not None:
            await self._event_bus.publish(
                StateChangedEvent(
                    previous_state=previous.value,
                    new_state=target.value,
                    reason=reason,
                    source="state_machine",
                )
            )
        return target

    def transition_to_sync(self, target: AssistantState, reason: str = "") -> AssistantState:
        """Transition synchronously (thread-safe), emitting via bound event loop if active."""
        previous = self._apply_transition(target)
        if previous is not None and self._event_bus is not None:
            self._event_bus.publish_threadsafe(
                StateChangedEvent(
                    previous_state=previous.value,
                    new_state=target.value,
                    reason=reason,
                    source="state_machine",
                )
            )
        return target

    def _apply_transition(self, target: AssistantState) -> AssistantState | None:
        with self._lock:
            if target == self._state:
                return None
            allowed = _ALLOWED_TRANSITIONS.get(self._state, frozenset())
            if target not in allowed:
                raise InvalidStateTransitionError(
                    f"Illegal state transition: {self._state.value} -> {target.value}"
                )
            previous = self._state
            self._state = target
            return previous
