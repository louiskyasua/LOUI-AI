"""Read-only access to the user's personal files outside the LOUI project."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.agent.tools import ToolRegistry, ToolSpec
from app.intelligence.types import ToolDefinition
from app.security.permissions import PermissionTier


_BLOCKED_DIRS = {
    ".git", "__pycache__", ".venv", "venv", "node_modules",
    ".ssh", ".gnupg", ".aws", ".azure", ".config",
    "appdata", "windows", "program files", "program files (x86)",
    "$recycle.bin", "system volume information",
}
_BLOCKED_NAMES = {
    ".env", "id_rsa", "id_ed25519", "credentials", "cookies",
    "login data", "web data", "local state", "token", "secrets",
}
_TEXT_SUFFIXES = {
    ".txt", ".md", ".rst", ".csv", ".json", ".yaml", ".yml",
    ".toml", ".ini", ".cfg", ".log", ".py", ".js", ".ts",
    ".html", ".css", ".xml", ".sql", ".ps1", ".bat", ".cmd",
}


def _personal_path(home: Path, supplied: str) -> Path:
    raw = Path(supplied).expanduser()
    candidate = (raw if raw.is_absolute() else home / raw).resolve()
    try:
        relative = candidate.relative_to(home)
    except ValueError as exc:
        raise ValueError("This tool is limited to your Windows user folder.") from exc
    if any(part.lower() in _BLOCKED_DIRS for part in relative.parts):
        raise ValueError("This folder is protected and unavailable to LOUI.")
    if candidate.name.lower() in _BLOCKED_NAMES or any(
        marker in candidate.name.lower()
        for marker in ("password", "secret", "credential", "cookie", "token")
    ):
        raise ValueError("This file appears to contain sensitive credentials.")
    return candidate


def register_computer_file_tools(registry: ToolRegistry, user_home: Path) -> None:
    """Register read-only listing and text reading across the user's home folder."""
    home = user_home.resolve()

    def list_files(args: dict[str, Any]) -> str:
        folder = _personal_path(home, args.get("path", "."))
        if not folder.is_dir():
            raise ValueError("The requested folder does not exist.")
        rows = []
        for child in sorted(folder.iterdir(), key=lambda item: item.name.lower()):
            if child.name.startswith(".") or child.name.lower() in _BLOCKED_NAMES:
                continue
            try:
                _personal_path(home, str(child))
            except (OSError, ValueError):
                continue
            rows.append(child.name + ("/" if child.is_dir() else ""))
        return "\\n".join(rows[:200]) or "This folder is empty."

    def read_file(args: dict[str, Any]) -> str:
        target = _personal_path(home, args["path"])
        if not target.is_file():
            raise ValueError("The requested file does not exist.")
        if target.suffix.lower() not in _TEXT_SUFFIXES:
            raise ValueError("This tool reads text/document files only, not binary files.")
        if target.stat().st_size > 128_000:
            raise ValueError("File is too large for this read tool (128 KB limit).")
        return target.read_text(encoding="utf-8")[:40_000]

    registry.register(ToolSpec(
        definition=ToolDefinition(
            name="list_computer_files",
            description="List personal files and folders anywhere inside the user's Windows home folder. Use paths such as Desktop, Documents, Downloads, Pictures, or relative subfolders.",
            parameters={
                "type": "object",
                "properties": {"path": {"type": "string", "description": "Path relative to the user's home folder, or an absolute path inside it. Defaults to the home folder."}},
                "required": [],
                "additionalProperties": False,
            },
        ),
        handler=list_files,
        tier=PermissionTier.READ_ONLY,
        target_paths=lambda args: (_personal_path(home, args.get("path", ".")),),
    ))
    registry.register(ToolSpec(
        definition=ToolDefinition(
            name="read_computer_file",
            description="Read a small UTF-8 text or code file anywhere inside the user's Windows home folder. Protected credential folders and binary files are excluded.",
            parameters={
                "type": "object",
                "properties": {"path": {"type": "string", "description": "Path relative to the user's home folder, or absolute path inside it."}},
                "required": ["path"],
                "additionalProperties": False,
            },
        ),
        handler=read_file,
        tier=PermissionTier.READ_ONLY,
        target_paths=lambda args: (_personal_path(home, args["path"]),),
    ))
