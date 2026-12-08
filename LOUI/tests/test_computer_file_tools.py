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


@pytest.mark.asyncio
async def test_write_requires_approval_and_creates_file_when_approved(tmp_path):
    docs = tmp_path / "Documents"
    docs.mkdir()
    registry = ToolRegistry()
    register_computer_file_tools(registry, tmp_path)
    executor = ToolExecutor(
        registry, PermissionGuard(tmp_path), AuditLogger(tmp_path / "logs")
    )
    call = ToolCall(
        "pc-write", "write_computer_file",
        {"path": "Documents/new.txt", "content": "created by LOUI"},
    )

    pending = await executor.execute(call, approved=False)
    assert pending.status == "confirmation_required"
    assert not (docs / "new.txt").exists()

    completed = await executor.execute(call, approved=True)
    assert completed.status == "completed"
    assert (docs / "new.txt").read_text(encoding="utf-8") == "created by LOUI"


@pytest.mark.asyncio
async def test_write_refuses_overwrite_and_move_delete_require_approval(tmp_path):
    docs = tmp_path / "Documents"
    docs.mkdir()
    source = docs / "old.txt"
    source.write_text("original", encoding="utf-8")
    registry = ToolRegistry()
    register_computer_file_tools(registry, tmp_path)
    executor = ToolExecutor(
        registry, PermissionGuard(tmp_path), AuditLogger(tmp_path / "logs")
    )

    overwrite_call = ToolCall(
        "pc-overwrite", "write_computer_file",
        {"path": "Documents/old.txt", "content": "replacement"},
    )
    overwrite_result = await executor.execute(overwrite_call, approved=True)
    assert overwrite_result.status == "failed"
    assert source.read_text(encoding="utf-8") == "original"

    move_call = ToolCall(
        "pc-move", "move_computer_file",
        {"source": "Documents/old.txt", "destination": "Documents/new.txt"},
    )
    pending_move = await executor.execute(move_call, approved=False)
    assert pending_move.status == "confirmation_required"
    assert source.exists()
    moved = await executor.execute(move_call, approved=True)
    assert moved.status == "completed"
    assert (docs / "new.txt").exists()

    delete_call = ToolCall("pc-delete", "delete_computer_file", {"path": "Documents/new.txt"})
    pending_delete = await executor.execute(delete_call, approved=False)
    assert pending_delete.status == "confirmation_required"
    assert (docs / "new.txt").exists()
    deleted = await executor.execute(delete_call, approved=True)
    assert deleted.status == "completed"
    assert not (docs / "new.txt").exists()
