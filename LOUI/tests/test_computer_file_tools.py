"""Tests for read-only personal computer file tools."""

import pytest

from app.agent.computer_file_tools import register_computer_file_tools
from app.agent.tools import ToolExecutor, ToolRegistry
from app.intelligence.types import ToolCall
from app.security.audit import AuditLogger
from app.security.permissions import PermissionGuard


@pytest.mark.asyncio
async def test_computer_tools_list_and_read_personal_files(tmp_path):
    documents = tmp_path / "Documents"
    documents.mkdir()
    (documents / "notes.txt").write_text("Hello from Documents", encoding="utf-8")
    registry = ToolRegistry()
    register_computer_file_tools(registry, tmp_path)
    executor = ToolExecutor(
        registry, PermissionGuard(tmp_path), AuditLogger(tmp_path / "logs")
    )

    listed = await executor.execute(
        ToolCall("pc-list", "list_computer_files", {"path": "Documents"})
    )
    read = await executor.execute(
        ToolCall("pc-read", "read_computer_file", {"path": "Documents/notes.txt"})
    )

    assert listed.status == "completed"
    assert "notes.txt" in listed.output
    assert read.status == "completed"
    assert read.output == "Hello from Documents"


@pytest.mark.asyncio
async def test_computer_tools_block_paths_outside_home_and_sensitive_folders(tmp_path):
    outside = tmp_path.parent / "outside.txt"
    outside.write_text("not allowed", encoding="utf-8")
    ssh = tmp_path / ".ssh"
    ssh.mkdir()
    (ssh / "id_ed25519").write_text("private", encoding="utf-8")

    registry = ToolRegistry()
    register_computer_file_tools(registry, tmp_path)
    executor = ToolExecutor(
        registry, PermissionGuard(tmp_path), AuditLogger(tmp_path / "logs")
    )

    outside_result = await executor.execute(
        ToolCall("pc-outside", "read_computer_file", {"path": str(outside)})
    )
    sensitive_result = await executor.execute(
        ToolCall("pc-sensitive", "read_computer_file", {"path": ".ssh/id_ed25519"})
    )

    assert outside_result.status == "blocked"
    assert sensitive_result.status == "blocked"


@pytest.mark.asyncio
async def test_computer_tools_reject_binary_files(tmp_path):
    (tmp_path / "photo.png").write_bytes(b"\\x89PNG")
    registry = ToolRegistry()
    register_computer_file_tools(registry, tmp_path)
    executor = ToolExecutor(
        registry, PermissionGuard(tmp_path), AuditLogger(tmp_path / "logs")
    )
    result = await executor.execute(
        ToolCall("pc-binary", "read_computer_file", {"path": "photo.png"})
    )
    assert result.status == "failed"

@pytest.mark.asyncio
async def test_computer_tools_can_read_an_explicitly_allowed_secondary_drive(tmp_path):
    home = tmp_path / "home"
    drive = tmp_path / "secondary"
    home.mkdir()
    drive.mkdir()
    (drive / "project.txt").write_text("Secondary drive content", encoding="utf-8")
    registry = ToolRegistry()
    register_computer_file_tools(registry, home, allowed_roots=(home, drive))
    executor = ToolExecutor(
        registry, PermissionGuard(home), AuditLogger(tmp_path / "logs")
    )

    result = await executor.execute(
        ToolCall("pc-secondary", "read_computer_file", {"path": str(drive / "project.txt")})
    )

    assert result.status == "completed"
    assert result.output == "Secondary drive content"
