"""Tests for read-only system status reporting."""

import pytest

from app.agent.system_tools import register_system_tools
from app.agent.tools import ToolExecutor, ToolRegistry
from app.intelligence.types import ToolCall
from app.security.audit import AuditLogger
from app.security.permissions import PermissionGuard


@pytest.mark.asyncio
async def test_system_status_returns_summary(tmp_path):
    registry = ToolRegistry()
    register_system_tools(registry)
    executor = ToolExecutor(registry, PermissionGuard(tmp_path), AuditLogger(tmp_path / "logs"))
    result = await executor.execute(ToolCall(call_id="status-1", name="get_system_status", arguments={}))
    assert result.status == "completed"
    assert "CPU usage" in result.output
    assert "Memory" in result.output


@pytest.mark.asyncio
async def test_active_window_tool_uses_read_only_window_reader(tmp_path):
    registry = ToolRegistry()
    register_system_tools(registry, window_reader=lambda: "Test Editor")
    executor = ToolExecutor(registry, PermissionGuard(tmp_path), AuditLogger(tmp_path / "logs"))
    result = await executor.execute(ToolCall(call_id="window-1", name="get_active_window", arguments={}))
    assert result.status == "completed"
    assert result.output == "Active window: Test Editor"
