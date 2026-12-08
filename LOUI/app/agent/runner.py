"""Bounded agent loop that connects model tool calls to LOUI's safe executor."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import replace
from typing import Any

from app.agent.tools import ToolExecutor
from app.intelligence.types import (
    BaseIntelligenceProvider,
    ChatMessage,
    IntelligenceChunk,
    IntelligenceRequest,
)
from app.security.permissions import TrustLevel

ApprovalHandler = Callable[[str, dict[str, Any], str], bool | Awaitable[bool]]


class AgentRunner:
    """Runs bounded model → tool → model cycles; only registered tools can execute."""

    def __init__(
        self,
        engine: BaseIntelligenceProvider,
        executor: ToolExecutor,
        tool_definitions: tuple,
        *,
        max_steps: int = 5,
        approval_handler: ApprovalHandler | None = None,
    ) -> None:
        self._engine = engine
        self._executor = executor
        self._tool_definitions = tool_definitions
        self._max_steps = max(1, min(int(max_steps), 12))
        self._approval_handler = approval_handler

    async def stream_generate(
        self,
        request: IntelligenceRequest,
        **kwargs: Any,
    ) -> AsyncIterator[IntelligenceChunk]:
        """Stream model output and execute approved, registered tool requests."""
        messages = list(request.messages)
        previous_response_id = request.previous_response_id
        continuation_messages: list[ChatMessage] = []

        for step in range(self._max_steps):
            current = replace(
                request,
                messages=(tuple(continuation_messages) if previous_response_id else tuple(messages)),
                tools=self._tool_definitions,
                previous_response_id=previous_response_id,
            )
            response_text: list[str] = []
            tool_calls = []
            response_id = None

            async for chunk in self._engine.stream_generate(current, **kwargs):
                if chunk.delta_text:
                    response_text.append(chunk.delta_text)
                if chunk.tool_calls:
                    tool_calls.extend(chunk.tool_calls)
                if chunk.response_id:
                    response_id = chunk.response_id
                yield chunk

            if not tool_calls:
                return

            messages.append(ChatMessage(
                role="assistant",
                content="".join(response_text),
                tool_calls=tuple(tool_calls),
            ))
            previous_response_id = response_id

            for call in tool_calls:
                approved = False
                if self._approval_handler is not None and self._executor.requires_confirmation(call.name):
                    approval = self._approval_handler(
                        call.name, call.arguments, call.call_id
                    )
                    if hasattr(approval, "__await__"):
                        approval = await approval
                    approved = bool(approval)

                result = await self._executor.execute(
                    call,
                    approved=approved,
                    trust_level=TrustLevel.TRUSTED_USER,
                )
                output = {
                    "status": result.status,
                    "output": result.output,
                    "reason": result.reason,
                }
                tool_message = ChatMessage(
                    role="tool",
                    content=json.dumps(output, ensure_ascii=False),
                    tool_call_id=call.call_id,
                    name=call.name,
                )
                messages.append(tool_message)
                continuation_messages.append(tool_message)
                yield IntelligenceChunk(
                    provider="loui_agent",
                    model_id="tool_executor",
                    capability_notices=(
                        f"{call.name}: {result.status}"
                        + (f" — {result.reason}" if result.reason else ""),
                    ),
                    finish_reason="tool_executed",
                )

        yield IntelligenceChunk(
            provider="loui_agent",
            model_id="agent_guard",
            capability_notices=(
                f"LOUI reached its {self._max_steps}-step limit. Ask it to continue if needed.",
            ),
            finish_reason="step_limit",
        )
