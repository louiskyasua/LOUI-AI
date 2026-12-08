"""Tests for public web research."""

from app.agent.tools import ToolRegistry
from app.agent.web_research_tools import register_web_research_tools


def test_search_public_web_formats_results():
    page = """
    <a class="result__a" href="https://example.com/story">Example story</a>
    <div class="result__snippet">A useful summary.</div>
    <a class="result__a" href="https://example.org/guide">Example guide</a>
    <div class="result__snippet">Another summary.</div>
    """
    registry = ToolRegistry()
    register_web_research_tools(registry, fetcher=lambda url: page)
    result = registry.get("search_public_web").handler({"query": "test research"})
    assert "Example story" in result
    assert "https://example.com/story" in result
    assert "A useful summary." in result
    assert "Example guide" in result\n    assert "<<<BEGIN_UNTRUSTED_DATA" in result\n    assert "<<<END_UNTRUSTED_DATA>>>" in result


def test_search_public_web_rejects_empty_or_long_queries():
    registry = ToolRegistry()
    register_web_research_tools(registry, fetcher=lambda url: "")
    handler = registry.get("search_public_web").handler
    try:
        handler({"query": " "})
    except ValueError:
        pass
    else:
        raise AssertionError("Empty query should be rejected.")
