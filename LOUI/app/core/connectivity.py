"""Online/offline connectivity monitor with anti-flapping hysteresis."""

from __future__ import annotations

import asyncio
import threading
import time
from dataclasses import dataclass

import httpx

from app.core.config import ConnectivityConfig
from app.core.events import ConnectivityChangedEvent, EventBus
from app.core.logging import get_logger

_logger = get_logger("core.connectivity")


@dataclass(frozen=True)
class ConnectivityStatus:
    """Current network and provider reachability status."""

    is_online: bool
    openai_reachable: bool
    ollama_reachable: bool
    force_offline: bool
    consecutive_failures: int
    consecutive_successes: int
    last_checked_at: float
    last_error: str = ""


class ConnectivityMonitor:
    """Monitors OpenAI internet reachability and local Ollama availability."""

    def __init__(
        self,
        config: ConnectivityConfig,
        ollama_base_url: str = "http://127.0.0.1:11434",
        event_bus: EventBus | None = None,
        initial_online: bool = True,
    ) -> None:
        self._config = config
        self._ollama_base_url = ollama_base_url.rstrip("/")
        self._event_bus = event_bus
        self._lock = threading.RLock()

        self._force_offline = config.force_offline
        self._is_online = False if self._force_offline else initial_online
        self._openai_reachable = self._is_online
        self._ollama_reachable = False
        self._consecutive_failures = 0
        self._consecutive_successes = 0
        self._last_checked_at = 0.0
        self._last_error = ""
        self._bg_task: asyncio.Task[None] | None = None

    @property
    def is_online(self) -> bool:
        with self._lock:
            return False if self._force_offline else self._is_online

    def status(self) -> ConnectivityStatus:
        with self._lock:
            return ConnectivityStatus(
                is_online=False if self._force_offline else self._is_online,
                openai_reachable=self._openai_reachable,
                ollama_reachable=self._ollama_reachable,
                force_offline=self._force_offline,
                consecutive_failures=self._consecutive_failures,
                consecutive_successes=self._consecutive_successes,
                last_checked_at=self._last_checked_at,
                last_error=self._last_error,
            )

    async def set_force_offline(self, force_offline: bool, reason: str = "user_toggle") -> None:
        changed = False
        new_effective = False
        with self._lock:
            prev_effective = False if self._force_offline else self._is_online
            self._force_offline = force_offline
            new_effective = False if self._force_offline else self._is_online
            changed = prev_effective != new_effective

        if changed:
            await self._emit_change(new_effective, reason=reason)

    async def report_online_success(self) -> bool:
        """Passive health signal from a successful OpenAI request."""
        changed = False
        with self._lock:
            self._openai_reachable = True
            self._consecutive_failures = 0
            self._consecutive_successes += 1
            self._last_error = ""
            self._last_checked_at = time.time()
            if not self._force_offline and not self._is_online:
                if self._consecutive_successes >= self._config.recovery_threshold:
                    self._is_online = True
                    changed = True
        if changed:
            await self._emit_change(True, reason="connectivity_restored")
        return changed

    async def report_online_failure(self, error: str) -> bool:
        """Passive health signal from a failed OpenAI network/timeout call."""
        changed = False
        with self._lock:
            self._openai_reachable = False
            self._consecutive_successes = 0
            self._consecutive_failures += 1
            self._last_error = error
            self._last_checked_at = time.time()
            if self._is_online and self._consecutive_failures >= self._config.failure_threshold:
                self._is_online = False
                changed = True
        if changed:
            await self._emit_change(False, reason=f"connectivity_lost: {error}")
        return changed

    async def probe_once(
        self,
        openai_probe_url: str = "https://api.openai.com/v1/models",
    ) -> ConnectivityStatus:
        """Actively probe OpenAI reachability (network-level) and local Ollama."""
        timeout = self._config.probe_timeout_seconds
        async with httpx.AsyncClient(timeout=timeout) as client:
            # 1. Probe local Ollama
            try:
                r_oll = await client.get(f"{self._ollama_base_url}/api/tags")
                ollama_ok = r_oll.status_code == 200
            except Exception:
                ollama_ok = False

            with self._lock:
                self._ollama_reachable = ollama_ok

            # 2. Probe OpenAI network reachability (401/200 both prove TLS+API endpoint up)
            if not self._force_offline:
                try:
                    r_oai = await client.get(openai_probe_url)
                    if r_oai.status_code < 500:
                        await self.report_online_success()
                    else:
                        await self.report_online_failure(f"HTTP {r_oai.status_code}")
                except Exception as exc:
                    await self.report_online_failure(f"{type(exc).__name__}: {exc}")

        return self.status()

    def start_background_polling(self) -> None:
        """Start periodic connectivity polling inside the active asyncio loop."""
        if self._bg_task is not None and not self._bg_task.done():
            return

        async def _poll_loop() -> None:
            while True:
                try:
                    await self.probe_once()
                except Exception as exc:
                    _logger.debug("Connectivity probe error: %s", exc)
                await asyncio.sleep(self._config.probe_interval_seconds)

        self._bg_task = asyncio.create_task(_poll_loop(), name="loui_connectivity_poll")

    async def stop_background_polling(self) -> None:
        if self._bg_task is not None:
            self._bg_task.cancel()
            try:
                await self._bg_task
            except asyncio.CancelledError:
                pass
            self._bg_task = None

    async def _emit_change(self, is_online: bool, reason: str) -> None:
        _logger.info("Connectivity changed -> online=%s (%s)", is_online, reason)
        if self._event_bus is not None:
            await self._event_bus.publish(
                ConnectivityChangedEvent(
                    is_online=is_online,
                    reason=reason,
                    source="connectivity_monitor",
                )
            )
