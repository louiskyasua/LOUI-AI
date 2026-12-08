"""Normalized intelligence types, capability contracts, and provider base interface."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ModelCapabilities:
    """Explicit capability contract for an online or offline model."""

    model_id: str
    provider: str
    is_local: bool
    supports_streaming: bool = True
    supports_tools: bool = False
    supports_vision: bool = False
    supports_web_search: bool = False
    supports_reasoning: bool = False
    max_context_tokens: int = 4096


@dataclass(frozen=True)
class ToolDefinition:
    """Typed tool schema passed to an intelligence provider."""

    name: str
    description: str
    parameters: dict[str, Any]


@dataclass(frozen=True)
class ToolCall:
    """Normalized tool call emitted by a model."""

    call_id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    raw_arguments: str = ""


@dataclass(frozen=True)
class Citation:
    """Normalized web/source citation attached to an assistant response."""

    title: str
    url: str


@dataclass(frozen=True)
class ChatMessage:
    """Normalized conversation turn."""

    role: str  # system | developer | user | assistant | tool
    content: str
    image_base64: tuple[str, ...] = ()
    image_mime_type: str = "image/png"
    tool_calls: tuple[ToolCall, ...] = ()
    tool_call_id: str = ""
    name: str = ""


@dataclass(frozen=True)
class UsageStats:
    """Normalized token and timing telemetry."""

    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    eval_duration_seconds: float = 0.0
    ttft_seconds: float = 0.0

    @property
    def tokens_per_second(self) -> float:
        if self.eval_duration_seconds <= 0 or self.output_tokens <= 0:
            return 0.0
        return round(self.output_tokens / self.eval_duration_seconds, 2)


@dataclass(frozen=True)
class IntelligenceRequest:
    """Provider-agnostic inference request."""

    messages: Sequence[ChatMessage]
    instructions: str = ""
    tier: str = "balanced"  # fast | balanced | deep_reasoning | vision_ui
    model_override: str | None = None
    provider_override: str | None = None  # auto | online | offline
    tools: Sequence[ToolDefinition] = ()
    enable_web_search: bool = False
    reasoning_effort: str | None = None  # low | medium | high
    temperature: float | None = None
    max_output_tokens: int | None = None
    stream: bool = True
    require_vision: bool = False
    previous_response_id: str | None = None


@dataclass(frozen=True)
class IntelligenceChunk:
    """Normalized streaming or final response chunk."""

    provider: str
    model_id: str
    delta_text: str = ""
    reasoning_summary_delta: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    citations: tuple[Citation, ...] = ()
    finish_reason: str | None = None
    response_id: str | None = None
    usage: UsageStats | None = None
    is_offline: bool = False
    capability_notices: tuple[str, ...] = ()


class ProviderUnavailableError(RuntimeError):
    """Raised when a provider cannot execute due to network/service unavailability."""


class ProviderAuthError(RuntimeError):
    """Raised when credentials are missing or rejected by the provider."""


class BaseIntelligenceProvider(ABC):
    """Abstract base interface for online and offline intelligence backends."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Provider identifier."""

    @abstractmethod
    def get_capabilities(self, model_id: str) -> ModelCapabilities:
        """Return explicit capability contract for the given model ID."""

    @abstractmethod
    async def health_check(self) -> bool:
        """Return True if the provider endpoint is currently reachable."""

    @abstractmethod
    def stream_generate(
        self,
        request: IntelligenceRequest,
        **kwargs: Any,
    ) -> AsyncIterator[IntelligenceChunk]:
        """Yield normalized response chunks for the given request."""
