"""Tests for allowlisted desktop application launching."""

import pytest

from app.agent.desktop_tools import register_desktop_tools
from app.agent.tools import ToolExecutor, ToolRegistry
from app.intelligence.types import ToolCall
from app.security.audit import AuditLogger
from app.security.permissions import PermissionGuard


@pytest.mark.asyncio
async def test_launch_application_uses_only_allowlisted_executable(tmp_path):
    launched = []
    registry = ToolRegistry()
    register_desktop_tools(registry, launcher=launched.append)
    executor = ToolExecutor(registry, PermissionGuard(tmp_path), AuditLogger(tmp_path / "logs"))

    result = await executor.execute(
        ToolCall(
            call_id="launch-1",
            name="launch_application",
            arguments={"application": "notepad"},
        )
    )

    assert result.status == "completed"
    assert launched == ["notepad.exe"]


@pytest.mark.asyncio
async def test_launch_application_rejects_arbitrary_commands(tmp_path):
    launched = []
    registry = ToolRegistry()
    register_desktop_tools(registry, launcher=launched.append)
    executor = ToolExecutor(registry, PermissionGuard(tmp_path), AuditLogger(tmp_path / "logs"))

    result = await executor.execute(
        ToolCall(
            call_id="launch-2",
            name="launch_application",
            arguments={"application": "powershell"},
        )
    )

    assert result.status == "failed"
    assert launched == []


@pytest.mark.asyncio
async def test_launch_application_rejects_extra_arguments(tmp_path):
    launched = []
    registry = ToolRegistry()
    register_desktop_tools(registry, launcher=launched.append)
    executor = ToolExecutor(registry, PermissionGuard(tmp_path), AuditLogger(tmp_path / "logs"))

    result = await executor.execute(
        ToolCall(
            call_id="launch-3",
            name="launch_application",
            arguments={"application": "notepad", "command": "whoami"},
        )
    )

    assert result.status == "invalid_arguments"
    assert launched == []
