"""Tests for safe public website opening."""

import pytest

from app.agent.browser_tools import register_browser_tools
from app.agent.tools import ToolExecutor, ToolRegistry
from app.intelligence.types import ToolCall
from app.security.audit import AuditLogger
from app.security.permissions import PermissionGuard


@pytest.mark.asyncio
async def test_open_website_opens_valid_public_url(tmp_path):
    opened = []
    registry = ToolRegistry()
    register_browser_tools(registry, opener=lambda url: opened.append(url) or True)
    executor = ToolExecutor(registry, PermissionGuard(tmp_path), AuditLogger(tmp_path / "logs"))

    result = await executor.execute(
        ToolCall(call_id="web-1", name="open_website", arguments={"url": "https://example.com"})
    )

    assert result.status == "completed"
    assert opened == ["https://example.com"]


@pytest.mark.asyncio
@pytest.mark.parametrize("url", [
    "file:///C:/Windows/win.ini",
    "javascript:alert(1)",
    "http://localhost/admin",
    "http://127.0.0.1/",
    "http://192.168.1.1/",
    "https://user:pass@example.com/",
])
async def test_open_website_rejects_unsafe_urls(tmp_path, url):
    opened = []
    registry = ToolRegistry()
    register_browser_tools(registry, opener=lambda value: opened.append(value) or True)
    executor = ToolExecutor(registry, PermissionGuard(tmp_path), AuditLogger(tmp_path / "logs"))

    result = await executor.execute(
        ToolCall(call_id="web-2", name="open_website", arguments={"url": url})
    )

    assert result.status == "failed"
    assert opened == []
