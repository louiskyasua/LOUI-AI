"""Read-only access to user files on mounted local drives."""

from __future__ import annotations

import string
from pathlib import Path
from typing import Any

from app.agent.tools import ToolRegistry, ToolSpec
from app.intelligence.types import ToolDefinition
from app.security.permissions import PermissionTier


_BLOCKED_DIRS = {
    ".git", "__pycache__", ".venv", "venv", "node_modules",
    ".ssh", ".gnupg", ".aws", ".azure", ".config",
    "appdata", "windows", "program files", "program files (x86)",
    "programdata", "$recycle.bin", "system volume information",
    "recovery", "perflogs",
}
_BLOCKED_NAMES = {
    ".env", "id_rsa", "id_ed25519", "credentials", "credentials.json",
    "cookies", "login data", "web data", "local state", "token",
    "token.json", "secrets",
}
_TEXT_SUFFIXES = {
    ".txt", ".md", ".rst", ".csv", ".json", ".yaml", ".yml",
    ".toml", ".ini", ".cfg", ".log", ".py", ".js", ".ts",
    ".html", ".css", ".xml", ".sql", ".ps1", ".bat", ".cmd",
}


def discover_local_roots(user_home: Path) -> tuple[Path, ...]:
    """Return the home folder and available Windows drive roots."""
    home = user_home.resolve()
    roots = [home]
    if __import__("os").name == "nt":
        for letter in string.ascii_uppercase:
            drive = Path(f"{letter}:/")
            if drive.exists():
                resolved = drive.resolve()
                if resolved not in roots:
                    roots.append(resolved)
    return tuple(roots)


def _allowed_path(roots: tuple[Path, ...], supplied: str) -> Path:
    raw = Path(supplied).expanduser()
    if not raw.is_absolute():
        raw = roots[0] / raw
    candidate = raw.resolve()
    relative_parts = None
    for root in roots:
        try:
            relative_parts = candidate.relative_to(root).parts
            break
        except ValueError:
            continue
    if relative_parts is None:
        raise ValueError("Path is outside LOUI's available local-drive roots.")
    if any(part.lower() in _BLOCKED_DIRS for part in relative_parts):
        raise ValueError("This system or application folder is protected.")
    name = candidate.name.lower()
    if name in _BLOCKED_NAMES or any(
        marker in name for marker in ("password", "secret", "credential", "cookie", "token")
    ):
        raise ValueError("This file appears to contain sensitive credentials.")
    return candidate


def register_computer_file_tools(
    registry: ToolRegistry,
    user_home: Path,
    allowed_roots: tuple[Path, ...] | None = None,
) -> None:
    """Register read-only listing and text reading across approved local roots."""
    roots = tuple(root.resolve() for root in (allowed_roots or discover_local_roots(user_home)))

    def list_roots(_: dict[str, Any]) -> str:
        return "\\n".join(str(root) for root in roots)

    def list_files(args: dict[str, Any]) -> str:
        folder = _allowed_path(roots, args.get("path", "."))
        if not folder.is_dir():
            raise ValueError("The requested folder does not exist.")
        rows = []
        for child in sorted(folder.iterdir(), key=lambda item: item.name.lower()):
            if child.name.startswith(".") or child.name.lower() in _BLOCKED_NAMES:
                continue
            try:
                _allowed_path(roots, str(child))
            except (OSError, ValueError):
                continue
            rows.append(child.name + ("/" if child.is_dir() else ""))
        return "\\n".join(rows[:200]) or "This folder is empty."

    def read_file(args: dict[str, Any]) -> str:
        target = _allowed_path(roots, args["path"])
        if not target.is_file():
            raise ValueError("The requested file does not exist.")
        if target.suffix.lower() not in _TEXT_SUFFIXES:
            raise ValueError("This tool reads supported text files only.")
        if target.stat().st_size > 128_000:
            raise ValueError("File is too large for this read tool (128 KB limit).")
        return target.read_text(encoding="utf-8")[:40_000]

    registry.register(ToolSpec(
        definition=ToolDefinition(
            name="list_computer_roots",
            description="Show the local folders and mounted Windows drive roots LOUI can access.",
            parameters={"type": "object", "properties": {}, "required": [], "additionalProperties": False},
        ),
        handler=list_roots,
        tier=PermissionTier.READ_ONLY,
        target_paths=lambda args: roots,
    ))
    registry.register(ToolSpec(
        definition=ToolDefinition(
            name="list_computer_files",
            description="List files and folders on the user's available local drives. Use an absolute path such as C:/Users/YourName/Downloads or a path relative to the user folder.",
            parameters={
                "type": "object",
                "properties": {"path": {"type": "string", "description": "Absolute path inside an available drive, or path relative to the user folder."}},
                "required": [],
                "additionalProperties": False,
            },
        ),
        handler=list_files,
        tier=PermissionTier.READ_ONLY,
        target_paths=lambda args: (_allowed_path(roots, args.get("path", ".")),),
    ))
    registry.register(ToolSpec(
        definition=ToolDefinition(
            name="read_computer_file",
            description="Read a small supported UTF-8 text or code file on an available local drive. Protected system and credential folders are excluded.",
            parameters={
                "type": "object",
                "properties": {"path": {"type": "string", "description": "Absolute path inside an available drive, or path relative to the user folder."}},
                "required": ["path"],
                "additionalProperties": False,
            },
        ),
        handler=read_file,
        tier=PermissionTier.READ_ONLY,
        target_paths=lambda args: (_allowed_path(roots, args["path"]),),
    ))
