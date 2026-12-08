"""Tests for safe public webpage reading."""

import pytest

from app.agent.page_read_tools import register_page_read_tools
from app.agent.tools import ToolRegistry


def test_read_public_webpage_extracts_title_and_visible_text():
    html = """
    <html><head><title>Example page</title>
    <script>ignore this script</script></head>
    <body><nav>Navigation text</nav><h1>Welcome</h1>
    <p>This is readable content.</p></body></html>
    """
    registry = ToolRegistry()
    register_page_read_tools(registry, fetcher=lambda url: html)
    result = registry.get("read_public_webpage").handler(
        {"url": "https://example.com"}
    )
    assert "Example page" in result
    assert "Welcome" in result
    assert "readable content" in result
    assert "ignore this script" not in result
    assert "Navigation text" not in result
    assert "untrusted data" in result\n    assert "<<<BEGIN_UNTRUSTED_DATA" in result\n    assert "<<<END_UNTRUSTED_DATA>>>" in result


def test_read_public_webpage_rejects_local_addresses_before_fetch():
    registry = ToolRegistry()
    register_page_read_tools(registry, fetcher=lambda url: "<p>no</p>")
    handler = registry.get("read_public_webpage").handler
    with pytest.raises(ValueError):
        handler({"url": "http://127.0.0.1"})
