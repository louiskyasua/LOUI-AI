"""Read-only computer health summary for LOUI."""

from __future__ import annotations

import ctypes
import os
import shutil
from pathlib import Path
from typing import Any

import psutil

from app.agent.tools import ToolRegistry, ToolSpec
from app.intelligence.types import ToolDefinition
from app.security.permissions import PermissionTier


def _read_active_window() -> str:
    if os.name != "nt":
        raise OSError("Active-window details are available on Windows only.")
    user32 = ctypes.windll.user32
    handle = user32.GetForegroundWindow()
    if not handle:
        return "No active window was detected."
    length = user32.GetWindowTextLengthW(handle)
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(handle, buffer, length + 1)
    title = buffer.value.strip()
    return title or "The active window has no title."


def register_system_tools(registry: ToolRegistry, *, window_reader=None) -> None:
    """Register read-only system status and foreground-window tools."""
    read_window = window_reader or _read_active_window

    def get_system_status(args: dict[str, Any]) -> str:
        cpu = psutil.cpu_percent(interval=0.2)
        memory = psutil.virtual_memory()
        disk = shutil.disk_usage(Path.home())
        lines = [
            f"CPU usage: {cpu:.0f}%",
            f"Memory: {memory.percent:.0f}% used ({memory.available / (1024 ** 3):.1f} GB available)",
            f"Home drive: {disk.free / (1024 ** 3):.1f} GB free",
        ]
        try:
            battery = psutil.sensors_battery()
        except (AttributeError, OSError):
            battery = None
        if battery is not None:
            state = "charging" if battery.power_plugged else "on battery"
            lines.append(f"Battery: {battery.percent:.0f}% ({state})")
        return "\n".join(lines)

    registry.register(ToolSpec(
        definition=ToolDefinition(
            name="get_active_window",
            description=(
                "Read the title of the currently focused desktop window. "
                "This is read-only and does not capture screenshots or keystrokes."
            ),
            parameters={"type": "object", "properties": {}, "required": [], "additionalProperties": False},
        ),
        handler=lambda args: f"Active window: {read_window()}",
        tier=PermissionTier.LOW_IMPACT,
    ))

    registry.register(ToolSpec(
        definition=ToolDefinition(
            name="get_system_status",
            description="Read current CPU, memory, disk space and available battery status. Read-only; makes no changes.",
            parameters={"type": "object", "properties": {}, "required": [], "additionalProperties": False},
        ),
        handler=get_system_status,
        tier=PermissionTier.LOW_IMPACT,
    ))
