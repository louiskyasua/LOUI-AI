"""Read-only computer health summary for LOUI."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import psutil

from app.agent.tools import ToolRegistry, ToolSpec
from app.intelligence.types import ToolDefinition
from app.security.permissions import PermissionTier


def register_system_tools(registry: ToolRegistry) -> None:
    """Register a read-only system status tool."""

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
            name="get_system_status",
            description="Read current CPU, memory, disk space and available battery status. Read-only; makes no changes.",
            parameters={"type": "object", "properties": {}, "required": [], "additionalProperties": False},
        ),
        handler=get_system_status,
        tier=PermissionTier.LOW_IMPACT,
    ))
