"""Unit tests for OpenAI Responses API request/response normalization."""

from types import SimpleNamespace

from app.core.config import load_config
from app.core.paths import ProjectPaths
from app.intelligence.types import (
    ChatMessage,
    IntelligenceRequest,
    ToolDefinition,
)
from app.integrations.openai.client import OpenAIResponsesProvider
from app.security.secrets import SecretManager


def _provider() -> OpenAIResponsesProvider:
    config = load_config(ProjectPaths.from_root())
    return OpenAIResponsesProvider(
        config=config,
        secret_manager=SecretManager(load_env=False),
        client=object(),  # These tests exercise pure request/response helpers only.
    )


def test_build_input_items_preserves_images_and_tool_outputs() -> None:
    provider = _provider()

    items = provider._build_input_items(
        [
            ChatMessage(
                role="user",
                content="Describe this",
                image_base64=("aGVsbG8=",),
                image_mime_type="image/jpeg",
            ),
            ChatMessage(
                role="tool",
                content='{"ok": true}',
                tool_call_id="call_123",
            ),
        ]
    )

    assert items[0]["role"] == "user"
    assert items[0]["content"] == [
        {"type": "input_text", "text": "Describe this"},
        {
            "type": "input_image",
            "image_url": "data:image/jpeg;base64,aGVsbG8=",
        },
    ]
    assert items[1] == {
        "type": "function_call_output",
        "call_id": "call_123",
        "output": '{"ok": true}',
    }


def test_build_tools_payload_includes_web_search_and_functions() -> None:
    provider = _provider()
    request = IntelligenceRequest(
        messages=[ChatMessage(role="user", content="Find a file")],
        enable_web_search=True,
        tools=[
            ToolDefinition(
                name="find_file",
                description="Find a file by name",
                parameters={"type": "object", "properties": {"name": {"type": "string"}}},
            )
        ],
    )

    payload = provider._build_tools_payload(request)

    assert payload[0] == {"type": "web_search"}
    assert payload[1]["type"] == "function"
    assert payload[1]["name"] == "find_file"
    assert payload[1]["parameters"]["type"] == "object"


def test_parse_non_stream_response_normalizes_text_tools_citations_and_usage() -> None:
    provider = _provider()
    response = SimpleNamespace(
        id="resp_123",
        output_text="Found one result.",
        output=[
            SimpleNamespace(
                type="function_call",
                call_id="call_456",
                id="item_456",
                name="find_file",
                arguments='{"name": "README.md"}',
            ),
            SimpleNamespace(
                type="message",
                content=[
                    SimpleNamespace(
                        annotations=[
                            SimpleNamespace(
                                type="url_citation",
                                url="https://example.com/docs",
                                title="Documentation",
                            )
                        ]
                    )
                ],
            ),
        ],
        usage=SimpleNamespace(input_tokens=10, output_tokens=5, total_tokens=15),
    )

    chunk = provider._parse_non_stream_response(response, "test-model", 0.75)

    assert chunk.delta_text == "Found one result."
    assert chunk.response_id == "resp_123"
    assert chunk.finish_reason == "completed"
    assert len(chunk.tool_calls) == 1
    assert chunk.tool_calls[0].call_id == "call_456"
    assert chunk.tool_calls[0].arguments == {"name": "README.md"}
    assert chunk.citations[0].url == "https://example.com/docs"
    assert chunk.usage is not None
    assert chunk.usage.total_tokens == 15


def test_resolve_model_for_request_honors_override_and_tier() -> None:
    provider = _provider()

    override_request = IntelligenceRequest(
        messages=[ChatMessage(role="user", content="Hi")],
        model_override="explicit-model",
    )
    assert provider.resolve_model_for_request(override_request) == "explicit-model"

    tier_request = IntelligenceRequest(
        messages=[ChatMessage(role="user", content="Hi")],
        tier="balanced",
    )
    assert provider.resolve_model_for_request(tier_request) == (
        provider._config.models.online.tiers["balanced"].model
    )
