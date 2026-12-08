"""Tests for safe, workspace-scoped built-in tools."""

import pytest

from app.agent.tools import ToolExecutor, ToolRegistry
from app.agent.workspace_tools import register_workspace_tools
from app.intelligence.types import ToolCall
from app.security.audit import AuditLogger
from app.security.permissions import PermissionGuard


@pytest.mark.asyncio
async def test_workspace_tools_list_and_read_only_project_files(tmp_path):
    (tmp_path / "hello.txt").write_text("hello LOUI", encoding="utf-8")
    registry = ToolRegistry()
    register_workspace_tools(registry, tmp_path)
    executor = ToolExecutor(
        registry, PermissionGuard(tmp_path), AuditLogger(tmp_path / "logs")
    )

    listed = await executor.execute(
        ToolCall("list-1", "list_project_files", {"path": "."})
    )
    read = await executor.execute(
        ToolCall("read-1", "read_project_file", {"path": "hello.txt"})
    )
    assert listed.status == "completed"
    assert "hello.txt" in listed.output
    assert read.status == "completed"
    assert read.output == "hello LOUI"


@pytest.mark.asyncio
async def test_workspace_tools_block_paths_outside_project(tmp_path):
    outside = tmp_path.parent / "outside-loui-secret.txt"
    outside.write_text("not for LOUI", encoding="utf-8")
    registry = ToolRegistry()
    register_workspace_tools(registry, tmp_path / "project")
    (tmp_path / "project").mkdir()
    executor = ToolExecutor(
        registry, PermissionGuard(tmp_path / "project"), AuditLogger(tmp_path / "logs")
    )
    result = await executor.execute(
        ToolCall("read-2", "read_project_file", {"path": "../outside-loui-secret.txt"})
    )
    assert result.status == "blocked"
    assert "not for LOUI" not in result.output
