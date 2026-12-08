"""Focused tests for Ollama response normalization."""

from app.core.config import load_config
from app.core.paths import ProjectPaths
from app.integrations.web.ollama_client import OllamaProvider


def _provider() -> OllamaProvider:
    return OllamaProvider(load_config(ProjectPaths.from_root()))


def test_non_streaming_tool_call_parses_json_string_arguments() -> None:
    provider = _provider()

    chunk = provider._parse_final_chunk(
        {
            "message": {
                "content": "Working.",
                "tool_calls": [
                    {
                        "function": {
                            "name": "search_files",
                            "arguments": '{"pattern": "*.py", "recursive": true}',
                        }
                    }
                ],
            },
            "prompt_eval_count": 12,
            "eval_count": 4,
            "done_reason": "stop",
        },
        model_id="test-model",
        elapsed=1.0,
        ttft=0.2,
        notices=(),
    )

    assert chunk.delta_text == "Working."
    assert len(chunk.tool_calls) == 1
    assert chunk.tool_calls[0].name == "search_files"
    assert chunk.tool_calls[0].arguments == {"pattern": "*.py", "recursive": True}
    assert chunk.tool_calls[0].raw_arguments == '{"pattern": "*.py", "recursive": true}'
    assert chunk.usage is not None
    assert chunk.usage.total_tokens == 16


def test_non_streaming_tool_call_handles_invalid_json_arguments() -> None:
    provider = _provider()

    chunk = provider._parse_final_chunk(
        {
            "message": {
                "tool_calls": [
                    {"function": {"name": "safe_tool", "arguments": "{invalid json"}}
                ]
            }
        },
        model_id="test-model",
        elapsed=0.5,
        ttft=0.1,
        notices=(),
    )

    assert chunk.tool_calls[0].arguments == {}
    assert chunk.tool_calls[0].raw_arguments == "{invalid json"


def test_response_decoder_rejects_malformed_json() -> None:
    import pytest

    from app.intelligence.types import ProviderUnavailableError

    with pytest.raises(ProviderUnavailableError, match="invalid JSON"):
        OllamaProvider._decode_json_object("{not json", "stream")


def test_response_decoder_rejects_non_object_json() -> None:
    import pytest

    from app.intelligence.types import ProviderUnavailableError

    with pytest.raises(ProviderUnavailableError, match="unexpected JSON value"):
        OllamaProvider._decode_json_object("[]", "chat response")
