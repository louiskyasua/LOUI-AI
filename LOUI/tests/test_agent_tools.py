"""Tests for LOUI's allowlisted and permission-gated tool execution."""

import json

import pytest

from app.agent.tools import ToolExecutor, ToolRegistry, ToolSpec
from app.intelligence.types import ToolCall, ToolDefinition
from app.security.audit import AuditLogger
from app.security.permissions import PermissionGuard, PermissionTier, TrustLevel


def make_executor(tmp_path, handler, tier=PermissionTier.READ_ONLY):
    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            definition=ToolDefinition(
                name="sample_tool",
                description="A test tool.",
                parameters={
                    "type": "object",
                    "properties": {"value": {"type": "string"}},
                    "required": ["value"],
                    "additionalProperties": False,
                },
            ),
            handler=handler,
            tier=tier,
        )
    )
    audit = AuditLogger(tmp_path / "logs")
    return ToolExecutor(
        registry,
        PermissionGuard(tmp_path),
        audit,
    ), registry, audit


@pytest.mark.asyncio
async def test_registered_read_only_tool_executes_and_is_audited(tmp_path):
    executor, _, audit = make_executor(tmp_path, lambda args: f"received {args['value']}")
    result = await executor.execute(
        ToolCall(call_id="call-1", name="sample_tool", arguments={"value": "hello"})
    )
    assert result.status == "completed"
    assert result.output == "received hello"
    record = json.loads(audit.path.read_text(encoding="utf-8").splitlines()[-1])
    assert record["outcome"] == "completed"


@pytest.mark.asyncio
async def test_unknown_tool_is_never_executed(tmp_path):
    called = False

    def handler(_args):
        nonlocal called
        called = True

    executor, _, _ = make_executor(tmp_path, handler)
    result = await executor.execute(
        ToolCall(call_id="call-2", name="not_registered", arguments={})
    )
    assert result.status == "rejected"
    assert not called


@pytest.mark.asyncio
async def test_invalid_arguments_are_rejected(tmp_path):
    called = False

    def handler(_args):
        nonlocal called
        called = True

    executor, _, _ = make_executor(tmp_path, handler)
    result = await executor.execute(
        ToolCall(call_id="call-3", name="sample_tool", arguments={"unexpected": "x"})
    )
    assert result.status == "invalid_arguments"
    assert not called


@pytest.mark.asyncio
async def test_elevated_tool_requires_approval(tmp_path):
    called = False

    def handler(_args):
        nonlocal called
        called = True
        return "done"

    executor, _, _ = make_executor(
        tmp_path, handler, tier=PermissionTier.ELEVATED_CONFIRM
    )
    call = ToolCall(call_id="call-4", name="sample_tool", arguments={"value": "x"})
    pending = await executor.execute(call)
    assert pending.status == "confirmation_required"
    assert pending.requires_confirmation
    assert not called

    approved = await executor.execute(call, approved=True)
    assert approved.status == "completed"
    assert called


@pytest.mark.asyncio
async def test_untrusted_external_content_cannot_trigger_tools(tmp_path):
    called = False

    def handler(_args):
        nonlocal called
        called = True

    executor, _, _ = make_executor(tmp_path, handler)
    result = await executor.execute(
        ToolCall(call_id="call-5", name="sample_tool", arguments={"value": "x"}),
        trust_level=TrustLevel.UNTRUSTED_EXTERNAL,
        approved=True,
    )
    assert result.status == "blocked"
    assert not called


def test_registry_rejects_duplicate_tool_names(tmp_path):
    executor, registry, _ = make_executor(tmp_path, lambda _args: "ok")
    spec = registry.get("sample_tool")
    with pytest.raises(ValueError, match="already registered"):
        registry.register(spec)
