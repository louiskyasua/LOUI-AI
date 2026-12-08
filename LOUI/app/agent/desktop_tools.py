"""Allowlisted Windows application launching without arbitrary shell commands."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable
from typing import Any

from app.agent.tools import ToolRegistry, ToolSpec
from app.intelligence.types import ToolDefinition
from app.security.permissions import PermissionTier


# Fixed executable names only: model output can choose an alias, never a command.
APPLICATIONS: dict[str, str] = {
    "calculator": "calc.exe",
    "explorer": "explorer.exe",
    "notepad": "notepad.exe",
    "paint": "mspaint.exe",
    "settings": "ms-settings:",
}

Launcher = Callable[[str], None]


def _launch_windows(executable: str) -> None:
    if os.name != "nt":
        raise OSError("Application launching is currently supported on Windows only.")
    if executable.endswith(":"):
        os.startfile(executable)  # type: ignore[attr-defined]
        return
    subprocess.Popen([executable], shell=False, close_fds=True)


def register_desktop_tools(
    registry: ToolRegistry,
    *,
    launcher: Launcher | None = None,
) -> None:
    """Register safe, allowlisted desktop application launching."""
    launch = launcher or _launch_windows

    def launch_application(args: dict[str, Any]) -> str:
        alias = args["application"].strip().lower()
        executable = APPLICATIONS.get(alias)
        if executable is None:
            allowed = ", ".join(sorted(APPLICATIONS))
            raise ValueError(f"Unsupported application. Choose one of: {allowed}.")
        launch(executable)
        return f"Launched {alias}."

    registry.register(ToolSpec(
        definition=ToolDefinition(
            name="launch_application",
            description=(
                "Open one allowlisted Windows app: calculator, explorer, notepad, "
                "paint, or settings. This tool cannot run arbitrary commands or "
                "launch an executable supplied by the model."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "application": {
                        "type": "string",
                        "enum": sorted(APPLICATIONS),
                        "description": "One supported application alias.",
                    }
                },
                "required": ["application"],
                "additionalProperties": False,
            },
        ),
        handler=launch_application,
        tier=PermissionTier.LOW_IMPACT,
    ))
