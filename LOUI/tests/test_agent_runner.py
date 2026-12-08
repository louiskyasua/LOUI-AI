"""Tests for the bounded LOUI agent reasoning/tool loop."""

from collections.abc import AsyncIterator

import pytest

from app.agent.runner import AgentRunner
from app.agent.tools import ToolExecutor, ToolRegistry, ToolSpec
from app.intelligence.types import (
    ChatMessage, IntelligenceChunk, IntelligenceRequest, ToolCall, ToolDefinition,
)
from app.security.audit import AuditLogger
from app.security.permissions import PermissionGuard, PermissionTier


class FakeEngine:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    async def stream_generate(self, request, **kwargs) -> AsyncIterator[IntelligenceChunk]:
        self.requests.append(request)
        for chunk in self.responses.pop(0):
            yield chunk


def make_runner(tmp_path, engine, handler, *, approval=None, max_steps=4):
    registry = ToolRegistry()
    registry.register(ToolSpec(
        definition=ToolDefinition(
            name="echo_tool",
            description="Echo a value.",
            parameters={
                "type": "object",
                "properties": {"value": {"type": "string"}},
                "required": ["value"],
                "additionalProperties": False,
            },
        ),
        handler=handler,
        tier=PermissionTier.READ_ONLY,
    ))
    executor = ToolExecutor(
        registry, PermissionGuard(tmp_path), AuditLogger(tmp_path / "logs")
    )
    return AgentRunner(
        engine, executor, registry.definitions(),
        max_steps=max_steps, approval_handler=approval,
    )


@pytest.mark.asyncio
async def test_agent_executes_tool_then_requests_final_answer(tmp_path):
    calls = []
    engine = FakeEngine([
        [IntelligenceChunk(
            provider="fake", model_id="test",
            tool_calls=(ToolCall("c1", "echo_tool", {"value": "hello"}),),
            response_id="resp-1",
        )],
        [IntelligenceChunk(provider="fake", model_id="test", delta_text="Finished.")],
    ])
    runner = make_runner(tmp_path, engine, lambda args: calls.append(args["value"]) or "hello")
    chunks = [c async for c in runner.stream_generate(
        IntelligenceRequest(messages=(ChatMessage("user", "Do it"),))
    )]
    assert calls == ["hello"]
    assert any(c.delta_text == "Finished." for c in chunks)
    assert len(engine.requests) == 2
    assert engine.requests[1].previous_response_id == "resp-1"
    assert engine.requests[1].messages[-1].role == "tool"


@pytest.mark.asyncio
async def test_agent_does_not_auto_approve_elevated_tool(tmp_path):
    called = []
    engine = FakeEngine([
        [IntelligenceChunk(
            provider="fake", model_id="test",
            tool_calls=(ToolCall("c2", "echo_tool", {"value": "x"}),),
        )],
        [IntelligenceChunk(provider="fake", model_id="test", delta_text="Needs approval.")],
    ])
    # Rebuild helper with elevated policy.
    registry = ToolRegistry()
    registry.register(ToolSpec(
        ToolDefinition("echo_tool", "Echo", {
            "type": "object", "properties": {"value": {"type": "string"}},
            "required": ["value"], "additionalProperties": False,
        }),
        lambda args: called.append(args["value"]),
        PermissionTier.ELEVATED_CONFIRM,
    ))
    executor = ToolExecutor(registry, PermissionGuard(tmp_path), AuditLogger(tmp_path / "logs"))
    runner = AgentRunner(engine, executor, registry.definitions())
    chunks = [c async for c in runner.stream_generate(
        IntelligenceRequest(messages=(ChatMessage("user", "Do it"),))
    )]
    assert called == []
    assert any("confirmation_required" in " ".join(c.capability_notices) for c in chunks)


@pytest.mark.asyncio
async def test_agent_stops_at_configured_step_limit(tmp_path):
    engine = FakeEngine([
        [IntelligenceChunk(provider="fake", model_id="test",
            tool_calls=(ToolCall("c3", "echo_tool", {"value": "x"}),))],
        [IntelligenceChunk(provider="fake", model_id="test",
            tool_calls=(ToolCall("c4", "echo_tool", {"value": "y"}),))],
    ])
    runner = make_runner(tmp_path, engine, lambda args: args["value"], max_steps=1)
    chunks = [c async for c in runner.stream_generate(
        IntelligenceRequest(messages=(ChatMessage("user", "Repeat"),))
    )]
    assert chunks[-1].finish_reason == "step_limit"
