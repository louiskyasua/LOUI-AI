"""Safe, bounded desktop navigation helpers for LOUI."""

from __future__ import annotations

import fnmatch
import os
from pathlib import Path
from typing import Any

from app.agent.computer_file_tools import _allowed_path, discover_local_roots
from app.agent.tools import ToolRegistry, ToolSpec
from app.intelligence.types import ToolDefinition
from app.security.permissions import PermissionTier


def register_desktop_control_tools(registry: ToolRegistry, user_home: Path) -> None:
    roots = discover_local_roots(user_home)

    def open_location(args: dict[str, Any]) -> str:
        target = _allowed_path(roots, args["path"])
        if not target.exists():
            raise ValueError("That file or folder does not exist.")
        if os.name != "nt":
            raise OSError("Opening desktop locations is supported on Windows only.")
        os.startfile(str(target))  # type: ignore[attr-defined]
        return f"Opened {target}."

    def find_files(args: dict[str, Any]) -> str:
        folder = _allowed_path(roots, args.get("path", str(user_home)))
        if not folder.is_dir():
            raise ValueError("Search location must be an existing folder.")
        pattern = args["pattern"].strip().lower()
        if not pattern or len(pattern) > 100:
            raise ValueError("Enter a filename pattern up to 100 characters.")
        max_depth = min(max(args.get("max_depth", 2), 1), 4)
        matches: list[str] = []
        pending = [(folder, 0)]
        while pending and len(matches) < 100:
            current, depth = pending.pop()
            try:
                children = sorted(current.iterdir(), key=lambda item: item.name.lower())
            except (OSError, PermissionError):
                continue
            for child in children:
                try:
                    safe = _allowed_path(roots, str(child))
                except (OSError, ValueError):
                    continue
                if fnmatch.fnmatch(child.name.lower(), pattern):
                    matches.append(str(child))
                    if len(matches) >= 100:
                        break
                if child.is_dir() and depth < max_depth and not child.name.startswith("."):
                    pending.append((safe, depth + 1))
        return "\n".join(matches) if matches else "No matching files found."

    registry.register(ToolSpec(
        definition=ToolDefinition(
            name="open_computer_location",
            description="Open an existing file or folder in its normal Windows app. Only paths inside available user drives are allowed; protected system and credential locations are blocked.",
            parameters={"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"], "additionalProperties": False},
        ),
        handler=open_location,
        tier=PermissionTier.LOW_IMPACT,
        target_paths=lambda args: (_allowed_path(roots, args["path"]),),
    ))
    registry.register(ToolSpec(
        definition=ToolDefinition(
            name="find_computer_files",
            description="Search filenames in a selected folder, with a bounded depth of at most four levels and 100 results. Use patterns such as *.pdf or report*.docx. Protected folders are skipped.",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "pattern": {"type": "string"},
                    "max_depth": {"type": "integer"},
                },
                "required": ["pattern"],
                "additionalProperties": False,
            },
        ),
        handler=find_files,
        tier=PermissionTier.READ_ONLY,
        target_paths=lambda args: (_allowed_path(roots, args.get("path", str(user_home))),),
    ))
