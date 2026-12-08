"""Live RAM/CPU ResourceGovernor for Project LOUI's 6-8 GB local AI budget."""

from __future__ import annotations

import asyncio
import inspect
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

import psutil

from app.core.config import LouiConfig
from app.core.events import EventBus, ResourceAlertEvent
from app.core.logging import get_logger

_logger = get_logger("core.resources")

_BYTES_PER_GB = 1024**3


@dataclass(frozen=True)
class ResourceSnapshot:
    """Point-in-time hardware and AI workload memory snapshot."""

    timestamp: float
    total_ram_gb: float
    available_ram_gb: float
    used_ram_gb: float
    ram_percent: float
    cpu_percent: float
    loui_rss_gb: float
    ollama_rss_gb: float
    registered_non_llm_gb: float
    estimated_combined_ai_gb: float


@dataclass
class ModelSlot:
    """Tracks a locally loaded AI model/component for TTL and pressure eviction."""

    slot_id: str
    category: str  # llm | vlm | stt | tts | embeddings | ocr
    model_name: str
    estimated_ram_gb: float
    idle_ttl_seconds: float = 180.0
    last_used_at: float = field(default_factory=time.monotonic)
    unload_fn: Callable[[], Any | Awaitable[Any]] | None = None

    def touch(self) -> None:
        self.last_used_at = time.monotonic()


@dataclass(frozen=True)
class LoadPlan:
    """Dynamic admission plan computed from live available RAM."""

    approved: bool
    model_id: str
    num_ctx: int
    unloaded_slots: tuple[str, ...] = ()
    stepped_down: bool = False
    reason: str = ""
    snapshot: ResourceSnapshot | None = None


class ResourceGovernor:
    """Monitors live system RAM/CPU and orchestrates local model loading/unloading."""

    def __init__(
        self,
        config: LouiConfig,
        event_bus: EventBus | None = None,
    ) -> None:
        self._config = config
        self._event_bus = event_bus
        self._slots: dict[str, ModelSlot] = {}
        self._lock = threading.RLock()
        self._process = psutil.Process()
        # Prime non-blocking CPU percent counter.
        psutil.cpu_percent(interval=None)

    def register_slot(self, slot: ModelSlot) -> None:
        """Register or update an active local model slot."""
        with self._lock:
            slot.touch()
            self._slots[slot.slot_id] = slot

    def touch_slot(self, slot_id: str) -> None:
        with self._lock:
            if slot_id in self._slots:
                self._slots[slot_id].touch()

    def unregister_slot(self, slot_id: str) -> None:
        with self._lock:
            self._slots.pop(slot_id, None)

    def get_active_slots(self) -> list[ModelSlot]:
        with self._lock:
            return list(self._slots.values())

    def measure_ollama_rss_gb(self) -> float:
        """Measure actual RSS memory of running Ollama processes."""
        total_bytes = 0
        for proc in psutil.process_iter(attrs=("name", "memory_info")):
            try:
                name = (proc.info.get("name") or "").lower()
                if "ollama" in name:
                    mem = proc.info.get("memory_info")
                    if mem is not None:
                        total_bytes += mem.rss
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue
        return total_bytes / _BYTES_PER_GB

    def snapshot(self) -> ResourceSnapshot:
        """Capture live RAM, CPU, and local AI memory usage via psutil."""
        vm = psutil.virtual_memory()
        cpu = psutil.cpu_percent(interval=None)
        try:
            loui_rss_gb = self._process.memory_info().rss / _BYTES_PER_GB
        except psutil.Error:
            loui_rss_gb = 0.0

        ollama_rss_gb = self.measure_ollama_rss_gb()
        with self._lock:
            non_llm_slots = sum(
                s.estimated_ram_gb
                for s in self._slots.values()
                if s.category not in ("llm", "vlm")
            )
            tracked_llm = sum(
                s.estimated_ram_gb
                for s in self._slots.values()
                if s.category in ("llm", "vlm")
            )

        effective_llm_gb = max(ollama_rss_gb, tracked_llm)
        combined_ai_gb = effective_llm_gb + non_llm_slots

        return ResourceSnapshot(
            timestamp=time.time(),
            total_ram_gb=round(vm.total / _BYTES_PER_GB, 3),
            available_ram_gb=round(vm.available / _BYTES_PER_GB, 3),
            used_ram_gb=round(vm.used / _BYTES_PER_GB, 3),
            ram_percent=round(vm.percent, 1),
            cpu_percent=round(cpu, 1),
            loui_rss_gb=round(loui_rss_gb, 3),
            ollama_rss_gb=round(ollama_rss_gb, 3),
            registered_non_llm_gb=round(non_llm_slots, 3),
            estimated_combined_ai_gb=round(combined_ai_gb, 3),
        )

    async def unload_slot(self, slot_id: str) -> bool:
        """Unload a registered slot cleanly via its callback."""
        with self._lock:
            slot = self._slots.pop(slot_id, None)
        if slot is None:
            return False

        if slot.unload_fn is not None:
            try:
                res = slot.unload_fn()
                if inspect.isawaitable(res):
                    await res
            except Exception as exc:
                # Keep tracking the model if unloading failed; otherwise the
                # governor could mistakenly approve another model load.
                with self._lock:
                    self._slots.setdefault(slot_id, slot)
                _logger.warning("Failed unloading slot '%s': %s", slot_id, exc)
                return False
        _logger.info("Unloaded local AI slot '%s' (%s)", slot_id, slot.model_name)
        return True

    async def unload_category(self, *categories: str, exclude_model: str | None = None) -> list[str]:
        """Unload all slots matching the given categories (except optional exclude_model)."""
        with self._lock:
            targets = [
                s.slot_id
                for s in self._slots.values()
                if s.category in categories and s.model_name != exclude_model
            ]
        unloaded: list[str] = []
        for slot_id in targets:
            if await self.unload_slot(slot_id):
                unloaded.append(slot_id)
        return unloaded

    async def evict_idle_slots(self, now: float | None = None) -> list[str]:
        """Evict auxiliary slots whose idle TTL has expired."""
        current = now if now is not None else time.monotonic()
        with self._lock:
            expired = [
                s.slot_id
                for s in self._slots.values()
                if s.idle_ttl_seconds > 0 and (current - s.last_used_at) >= s.idle_ttl_seconds
            ]
        unloaded: list[str] = []
        for slot_id in expired:
            if await self.unload_slot(slot_id):
                unloaded.append(slot_id)
        return unloaded

    async def on_mode_online(self) -> list[str]:
        """Enforce zero-LLM local residency when operating online."""
        return await self.unload_category("llm", "vlm")

    def _lookup_candidate_ram_gb(self, model_id: str) -> float:
        for cand in self._config.models.offline.candidates:
            if cand.id == model_id:
                return cand.approx_ram_gb
        # Conservative default for unlisted models.
        return 5.5

    async def plan_local_llm_load(
        self,
        preferred_model: str,
        require_vision: bool = False,
    ) -> LoadPlan:
        """Compute a dynamic load plan based on live available RAM and 6-8 GB budget."""
        unloaded: list[str] = []

        # 1. Mutual exclusion: unload any other resident LLM/VLM before loading target.
        unloaded.extend(await self.unload_category("llm", "vlm", exclude_model=preferred_model))

        # 2. Reclaim idle auxiliary slots first.
        unloaded.extend(await self.evict_idle_slots())

        snap = self.snapshot()
        hw = self._config.hardware
        off_cfg = self._config.models.offline

        # Check if preferred model is already resident in Ollama/slots.
        already_resident = any(
            s.category in ("llm", "vlm") and s.model_name == preferred_model
            for s in self.get_active_slots()
        )
        effective_avail = snap.available_ram_gb + (
            self._lookup_candidate_ram_gb(preferred_model) if already_resident else 0.0
        )

        # Maximum RAM we can allow for the LLM while respecting BOTH:
        # (a) hardware.max_combined_ai_ram_gb (7.5 GB default)
        # (b) hardware.min_system_free_ram_gb (2.5 GB OS safety floor)
        max_by_ai_budget = max(0.0, hw.max_combined_ai_ram_gb - snap.registered_non_llm_gb)
        max_by_free_ram = max(0.0, effective_avail - hw.min_system_free_ram_gb)
        allowed_llm_gb = min(max_by_ai_budget, max_by_free_ram)

        preferred_ram = self._lookup_candidate_ram_gb(preferred_model)

        # If tight, evict all non-essential auxiliary slots (stt, embeddings, ocr).
        if preferred_ram > allowed_llm_gb:
            evicted_aux = await self.unload_category("stt", "embeddings", "ocr")
            if evicted_aux:
                unloaded.extend(evicted_aux)
                snap = self.snapshot()
                effective_avail = snap.available_ram_gb + (
                    preferred_ram if already_resident else 0.0
                )
                max_by_ai_budget = max(0.0, hw.max_combined_ai_ram_gb - snap.registered_non_llm_gb)
                max_by_free_ram = max(0.0, effective_avail - hw.min_system_free_ram_gb)
                allowed_llm_gb = min(max_by_ai_budget, max_by_free_ram)

        # Tier 1: Preferred model with full default_num_ctx (4096)
        if preferred_ram <= allowed_llm_gb:
            return LoadPlan(
                approved=True,
                model_id=preferred_model,
                num_ctx=off_cfg.default_num_ctx,
                unloaded_slots=tuple(unloaded),
                stepped_down=False,
                reason="Live RAM and AI budget comfortably accommodate preferred model.",
                snapshot=snap,
            )

        # Tier 2: Preferred model with reduced fallback_num_ctx (2048, saves ~0.4-0.7 GB KV cache)
        reduced_ram_est = max(1.5, preferred_ram - 0.5)
        if reduced_ram_est <= allowed_llm_gb:
            await self._emit_alert(
                "info",
                snap,
                f"Tight live RAM ({snap.available_ram_gb:.2f} GB free); reducing num_ctx to {off_cfg.fallback_num_ctx}.",
            )
            return LoadPlan(
                approved=True,
                model_id=preferred_model,
                num_ctx=off_cfg.fallback_num_ctx,
                unloaded_slots=tuple(unloaded),
                stepped_down=True,
                reason=f"Reduced context window to {off_cfg.fallback_num_ctx} due to live RAM headroom.",
                snapshot=snap,
            )

        # Tier 3: Step down to compact quantized light model (if compatible with vision req)
        light_model = off_cfg.default_vision_model if require_vision else off_cfg.fallback_light_model
        light_ram = self._lookup_candidate_ram_gb(light_model)
        if light_model != preferred_model and light_ram <= allowed_llm_gb:
            await self._emit_alert(
                "warning",
                snap,
                f"Live RAM {snap.available_ram_gb:.2f} GB free; stepping down from {preferred_model} to {light_model}.",
            )
            return LoadPlan(
                approved=True,
                model_id=light_model,
                num_ctx=off_cfg.fallback_num_ctx,
                unloaded_slots=tuple(unloaded),
                stepped_down=True,
                reason=f"Stepped down to lighter quantized model '{light_model}' to protect 6-8 GB budget.",
                snapshot=snap,
            )

        # Tier 4: Emergency check — refuse load rather than crashing/thrashing OS
        msg = (
            f"Insufficient live RAM ({snap.available_ram_gb:.2f} GB free, "
            f"allowed LLM budget {allowed_llm_gb:.2f} GB) to safely load '{preferred_model}'."
        )
        await self._emit_alert("critical", snap, msg)
        return LoadPlan(
            approved=False,
            model_id=preferred_model,
            num_ctx=off_cfg.fallback_num_ctx,
            unloaded_slots=tuple(unloaded),
            stepped_down=True,
            reason=msg,
            snapshot=snap,
        )

    async def _emit_alert(self, level: str, snap: ResourceSnapshot, message: str) -> None:
        _logger.log(
            30 if level in ("warning", "critical") else 20,
            "ResourceGovernor [%s]: %s",
            level,
            message,
        )
        if self._event_bus is not None:
            await self._event_bus.publish(
                ResourceAlertEvent(
                    level=level,
                    available_ram_gb=snap.available_ram_gb,
                    ai_ram_gb=snap.estimated_combined_ai_gb,
                    message=message,
                    source="resource_governor",
                )
            )
