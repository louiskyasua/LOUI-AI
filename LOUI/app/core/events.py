"""Async and thread-safe event bus for Project LOUI subsystems."""

from __future__ import annotations

import asyncio
import inspect
import threading
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, TypeVar
from uuid import uuid4

from app.core.logging import get_logger

_logger = get_logger("core.events")


@dataclass(frozen=True)
class BaseEvent:
    """Base immutable event emitted across LOUI subsystems."""

    event_id: str = field(default_factory=lambda: uuid4().hex, kw_only=True)
    timestamp: float = field(default_factory=time.time, kw_only=True)
    source: str = field(default="core", kw_only=True)


@dataclass(frozen=True)
class StateChangedEvent(BaseEvent):
    previous_state: str
    new_state: str
    reason: str = ""


@dataclass(frozen=True)
class ConnectivityChangedEvent(BaseEvent):
    is_online: bool
    reason: str = ""


@dataclass(frozen=True)
class MessageEvent(BaseEvent):
    role: str  # user | assistant | system
    content: str
    is_partial: bool = False
    model_id: str = ""


@dataclass(frozen=True)
class ToolExecutionEvent(BaseEvent):
    tool_name: str
    status: str  # requested | approved | denied | completed | failed
    tier: str = ""
    summary: str = ""


@dataclass(frozen=True)
class SecurityAuditEvent(BaseEvent):
    action: str
    decision: str
    tier: str
    detail: str = ""


@dataclass(frozen=True)
class ResourceAlertEvent(BaseEvent):
    level: str  # info | warning | critical
    available_ram_gb: float
    ai_ram_gb: float
    message: str


@dataclass(frozen=True)
class SystemAlertEvent(BaseEvent):
    level: str  # info | warning | error
    message: str


EventT = TypeVar("EventT", bound=BaseEvent)
EventHandler = Callable[[Any], Any | Awaitable[Any]]


class EventBus:
    """Publish/subscribe event bus supporting sync and async subscribers."""

    def __init__(self) -> None:
        self._subscribers: dict[type[BaseEvent] | None, list[EventHandler]] = defaultdict(list)
        self._lock = threading.RLock()
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """Bind an asyncio event loop for cross-thread publish_threadsafe calls."""
        with self._lock:
            self._loop = loop

    def subscribe(
        self,
        event_type: type[EventT] | None,
        handler: EventHandler,
    ) -> Callable[[], None]:
        """Register a handler for a specific event type, or None for all events."""
        with self._lock:
            handlers = self._subscribers[event_type]
            if handler not in handlers:
                handlers.append(handler)

        def unsubscribe() -> None:
            self.unsubscribe(event_type, handler)

        return unsubscribe

    def unsubscribe(self, event_type: type[BaseEvent] | None, handler: EventHandler) -> None:
        """Remove a previously registered handler."""
        with self._lock:
            handlers = self._subscribers.get(event_type)
            if handlers and handler in handlers:
                handlers.remove(handler)

    async def publish(self, event: BaseEvent) -> None:
        """Deliver an event to matching subscribers with exception isolation."""
        with self._lock:
            specific = list(self._subscribers.get(type(event), ()))
            wildcard = list(self._subscribers.get(None, ()))
        handlers = [*specific, *wildcard]

        for handler in handlers:
            try:
                result = handler(event)
                if inspect.isawaitable(result):
                    await result
            except Exception as exc:
                _logger.exception(
                    "Event subscriber %s failed for %s: %s",
                    getattr(handler, "__name__", repr(handler)),
                    type(event).__name__,
                    exc,
                )

    def publish_threadsafe(self, event: BaseEvent) -> None:
        """Publish an event from a worker thread into the bound asyncio loop."""
        with self._lock:
            loop = self._loop

        if loop is not None and loop.is_running():
            asyncio.run_coroutine_threadsafe(self.publish(event), loop)
            return

        # Fallback for synchronous/test contexts without a running bound loop.
        try:
            running = asyncio.get_running_loop()
            running.create_task(self.publish(event))
        except RuntimeError:
            asyncio.run(self.publish(event))
