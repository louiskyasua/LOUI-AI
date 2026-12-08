"""Workspace-scoped project inspection and approval-gated file creation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.agent.tools import ToolRegistry, ToolSpec
from app.intelligence.types import ToolDefinition
from app.security.permissions import PermissionTier


_IGNORED = {".git", "__pycache__", ".venv", "venv", ".env"}


def _safe_path(root: Path, relative: str) -> Path:
    candidate = (root / relative).resolve()
    try:
        candidate.relative_to(root.resolve())
    except ValueError as exc:
        raise ValueError("Path must stay inside the LOUI project workspace.") from exc
    if any(part.lower() in _IGNORED for part in candidate.relative_to(root.resolve()).parts):
        raise ValueError("This project path is restricted.")
    return candidate


def register_workspace_tools(registry: ToolRegistry, workspace_root: Path) -> None:
    """Register a small set of safe, read-only project inspection tools."""
    root = workspace_root.resolve()

    def list_files(args: dict[str, Any]) -> str:
        folder = _safe_path(root, args.get("path", "."))
        if not folder.is_dir():
            raise ValueError("The requested project folder does not exist.")
        entries = sorted(
            child.name + ("/" if child.is_dir() else "")
            for child in folder.iterdir()
            if child.name.lower() not in _IGNORED and not child.name.startswith(".")
        )
        return "\n".join(entries[:200]) or "This folder is empty."

    def read_file(args: dict[str, Any]) -> str:
        target = _safe_path(root, args["path"])
        if not target.is_file():
            raise ValueError("The requested project file does not exist.")
        if target.stat().st_size > 64_000:
            raise ValueError("File is too large for this read tool (64 KB limit).")
        return target.read_text(encoding="utf-8")[:20_000]
    def create_file(args: dict[str, Any]) -> str:
        target = _safe_path(root, args["path"])
        if not target.parent.is_dir():
            raise ValueError("The parent project folder must already exist.")
        if target.exists():
            raise FileExistsError("File already exists; LOUI will not overwrite it.")
        content = args["content"]
        if len(content.encode("utf-8")) > 32_000:
            raise ValueError("New file content exceeds the 32 KB limit.")
        # Exclusive creation prevents accidental overwrite and races.
        with target.open("x", encoding="utf-8", newline="") as handle:
            handle.write(content)
        return f"Created {target.relative_to(root).as_posix()} ({len(content)} characters)."

    registry.register(ToolSpec(
        definition=ToolDefinition(
            name="create_project_file",
            description="Create a new UTF-8 text file inside the LOUI project. Never overwrites existing files and always requires user approval.",
            parameters={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "New project-relative file path."},
                    "content": {"type": "string", "description": "Text to write (maximum 32 KB)."},
                },
                "required": ["path", "content"],
                "additionalProperties": False,
            },
        ),
        handler=create_file,
        tier=PermissionTier.ELEVATED_CONFIRM,
        target_paths=lambda args: (_safe_path(root, args["path"]),),
    ))


    registry.register(ToolSpec(
        definition=ToolDefinition(
            name="list_project_files",
            description="List files and folders inside the LOUI project workspace.",
            parameters={
                "type": "object",
                "properties": {"path": {"type": "string", "description": "Project-relative folder, default '.'."}},
                "required": [],
                "additionalProperties": False,
            },
        ),
        handler=list_files,
        tier=PermissionTier.READ_ONLY,
        target_paths=lambda args: (_safe_path(root, args.get("path", ".")),),
    ))
    registry.register(ToolSpec(
        definition=ToolDefinition(
            name="read_project_file",
            description="Read a small UTF-8 text file inside the LOUI project workspace.",
            parameters={
                "type": "object",
                "properties": {"path": {"type": "string", "description": "Project-relative file path."}},
                "required": ["path"],
                "additionalProperties": False,
            },
        ),
        handler=read_file,
        tier=PermissionTier.READ_ONLY,
        target_paths=lambda args: (_safe_path(root, args["path"]),),
    ))
