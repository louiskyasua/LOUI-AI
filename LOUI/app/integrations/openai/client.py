"""OpenAI Responses API integration with actual account model verification."""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

from openai import (
    APIConnectionError,
    APITimeoutError,
    AsyncOpenAI,
    AuthenticationError,
    PermissionDeniedError,
    RateLimitError,
)

from app.core.config import LouiConfig
from app.core.logging import get_logger
from app.intelligence.types import (
    BaseIntelligenceProvider,
    ChatMessage,
    Citation,
    IntelligenceChunk,
    IntelligenceRequest,
    ModelCapabilities,
    ProviderAuthError,
    ProviderUnavailableError,
    ToolCall,
    UsageStats,
)
from app.security.redaction import redact_secrets
from app.security.secrets import SecretManager

_logger = get_logger("integrations.openai")


@dataclass(frozen=True)
class ModelVerificationReport:
    """Result of checking configured OpenAI models against the live API account."""

    verified: bool
    account_model_count: int
    available_model_ids: tuple[str, ...]
    resolved_default_model: str
    resolved_tiers: dict[str, str] = field(default_factory=dict)
    missing_configured_models: tuple[str, ...] = ()
    error: str = ""


class OpenAIResponsesProvider(BaseIntelligenceProvider):
    """Online intelligence provider built on the OpenAI Responses API."""

    def __init__(
        self,
        config: LouiConfig,
        secret_manager: SecretManager,
        client: AsyncOpenAI | None = None,
    ) -> None:
        self._config = config
        self._secrets = secret_manager
        self._injected_client = client
        self._cached_client: AsyncOpenAI | None = client
        self._verified_models: set[str] = set()
        self._resolved_tiers: dict[str, str] = {}
        self._resolved_default: str | None = None

    @property
    def name(self) -> str:
        return "openai_responses"

    def _get_client(self) -> AsyncOpenAI:
        if self._injected_client is not None:
            return self._injected_client
        api_key = self._secrets.get_secret("OPENAI_API_KEY")
        if not api_key:
            raise ProviderAuthError(
                "OPENAI_API_KEY is not configured in environment, .env, or Windows Credential Manager."
            )
        if self._cached_client is None:
            self._cached_client = AsyncOpenAI(api_key=api_key, timeout=60.0)
        return self._cached_client

    def _sanitize_error(self, exc: Exception) -> str:
        return redact_secrets(
            f"{type(exc).__name__}: {exc}",
            extra_secrets=self._secrets.get_registered_secrets(),
        )

    def get_capabilities(self, model_id: str) -> ModelCapabilities:
        for tier_cfg in self._config.models.online.tiers.values():
            if tier_cfg.model == model_id:
                return ModelCapabilities(
                    model_id=model_id,
                    provider=self.name,
                    is_local=False,
                    supports_streaming=True,
                    supports_tools=tier_cfg.supports_tools,
                    supports_vision=tier_cfg.supports_vision,
                    supports_web_search=tier_cfg.supports_web_search,
                    supports_reasoning=tier_cfg.supports_reasoning,
                    max_context_tokens=tier_cfg.max_context_tokens,
                )
        # Sensible defaults for verified fallback models on the account.
        return ModelCapabilities(
            model_id=model_id,
            provider=self.name,
            is_local=False,
            supports_streaming=True,
            supports_tools=True,
            supports_vision=True,
            supports_web_search=True,
            supports_reasoning=True,
            max_context_tokens=200_000,
        )

    async def verify_available_models(self) -> ModelVerificationReport:
        """Query `client.models.list()` to verify actual API account model access."""
        try:
            client = self._get_client()
            page = await client.models.list()
            available_ids = sorted({m.id for m in page.data if getattr(m, "id", None)})
        except ProviderAuthError as exc:
            return ModelVerificationReport(
                verified=False,
                account_model_count=0,
                available_model_ids=(),
                resolved_default_model=self._config.models.online.default_model,
                error=str(exc),
            )
        except (AuthenticationError, PermissionDeniedError) as exc:
            msg = self._sanitize_error(exc)
            return ModelVerificationReport(
                verified=False,
                account_model_count=0,
                available_model_ids=(),
                resolved_default_model=self._config.models.online.default_model,
                error=f"OpenAI authentication failed: {msg}",
            )
        except Exception as exc:
            msg = self._sanitize_error(exc)
            return ModelVerificationReport(
                verified=False,
                account_model_count=0,
                available_model_ids=(),
                resolved_default_model=self._config.models.online.default_model,
                error=f"Failed querying OpenAI models: {msg}",
            )

        avail_set = set(available_ids)
        self._verified_models = avail_set

        online_cfg = self._config.models.online
        missing: list[str] = []
        resolved_tiers: dict[str, str] = {}

        # Preferred fallback ranking across model families if a configured ID isn't enabled.
        fallback_priority = (
            "gpt-6.2-sol",
            "gpt-6.1-sol",
            "gpt-6.2-astra",
            "gpt-6.1-terra",
            "gpt-6-luna",
            "gpt-5.6-sol",
            "gpt-5",
            "gpt-4.1",
            "gpt-4o",
            "o4-mini",
            "gpt-4o-mini",
        )
        best_available_fallback = next(
            (cand for cand in fallback_priority if cand in avail_set),
            next((m for m in available_ids if m.startswith(("gpt-", "o3", "o4"))), online_cfg.default_model),
        )

        resolved_default = (
            online_cfg.default_model
            if online_cfg.default_model in avail_set
            else best_available_fallback
        )
        if online_cfg.default_model not in avail_set:
            missing.append(online_cfg.default_model)

        for tier_name, tier_cfg in online_cfg.tiers.items():
            if tier_cfg.model in avail_set:
                resolved_tiers[tier_name] = tier_cfg.model
            else:
                missing.append(tier_cfg.model)
                resolved_tiers[tier_name] = resolved_default

        self._resolved_default = resolved_default
        self._resolved_tiers = resolved_tiers
        _logger.info(
            "Verified %d OpenAI models on account; default=%s, missing=%s",
            len(available_ids),
            resolved_default,
            missing,
        )
        return ModelVerificationReport(
            verified=True,
            account_model_count=len(available_ids),
            available_model_ids=tuple(available_ids),
            resolved_default_model=resolved_default,
            resolved_tiers=resolved_tiers,
            missing_configured_models=tuple(dict.fromkeys(missing)),
        )

    def resolve_model_for_request(self, request: IntelligenceRequest) -> str:
        """Select the effective OpenAI model ID using verified account access when available."""
        if request.model_override:
            return request.model_override

        online_cfg = self._config.models.online
        if request.require_vision and "vision_ui" in online_cfg.tiers:
            tier_key = "vision_ui"
        else:
            tier_key = request.tier

        if tier_key in self._resolved_tiers:
            return self._resolved_tiers[tier_key]
        if tier_key in online_cfg.tiers:
            return online_cfg.tiers[tier_key].model
        return self._resolved_default or online_cfg.default_model

    async def health_check(self) -> bool:
        try:
            client = self._get_client()
            await client.models.list()
            return True
        except Exception:
            return False

    def _build_input_items(self, messages: list[ChatMessage] | tuple[ChatMessage, ...] | Any) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for msg in messages:
            if msg.role == "tool":
                items.append({
                    "type": "function_call_output",
                    "call_id": msg.tool_call_id,
                    "output": msg.content,
                })
                continue

            if msg.image_base64:
                content_parts: list[dict[str, Any]] = []
                if msg.content:
                    content_parts.append({"type": "input_text", "text": msg.content})
                for b64 in msg.image_base64:
                    content_parts.append({
                        "type": "input_image",
                        "image_url": f"data:{msg.image_mime_type};base64,{b64}",
                    })
                items.append({"role": msg.role, "content": content_parts})
            else:
                items.append({"role": msg.role, "content": msg.content})
        return items

    def _build_tools_payload(self, request: IntelligenceRequest) -> list[dict[str, Any]]:
        tools: list[dict[str, Any]] = []
        if request.enable_web_search:
            tools.append({"type": "web_search"})
        for tool in request.tools:
            tools.append({
                "type": "function",
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.parameters,
            })
        return tools

    async def stream_generate(
        self,
        request: IntelligenceRequest,
        **kwargs: Any,
    ) -> AsyncIterator[IntelligenceChunk]:
        client = self._get_client()
        model_id = self.resolve_model_for_request(request)
        caps = self.get_capabilities(model_id)

        payload: dict[str, Any] = {
            "model": model_id,
            "input": self._build_input_items(request.messages),
            "stream": request.stream,
        }
        if request.instructions:
            payload["instructions"] = request.instructions
        if request.previous_response_id:
            payload["previous_response_id"] = request.previous_response_id
        if request.max_output_tokens is not None:
            payload["max_output_tokens"] = request.max_output_tokens
        if request.temperature is not None:
            payload["temperature"] = request.temperature

        effort = request.reasoning_effort or self._config.intelligence.default_reasoning_effort
        if caps.supports_reasoning and effort:
            payload["reasoning"] = {"effort": effort}

        tools_payload = self._build_tools_payload(request)
        if tools_payload:
            payload["tools"] = tools_payload

        start_time = time.perf_counter()
        first_token_time: float | None = None

        try:
            if not request.stream:
                resp = await client.responses.create(**payload)
                elapsed = time.perf_counter() - start_time
                yield self._parse_non_stream_response(resp, model_id, elapsed)
                return

            stream = await client.responses.create(**payload)
            collected_calls: list[ToolCall] = []
            collected_citations: list[Citation] = []
            response_id: str | None = None

            async for event in stream:
                etype = getattr(event, "type", "")

                if etype == "response.created":
                    resp_obj = getattr(event, "response", None)
                    response_id = getattr(resp_obj, "id", response_id)

                elif etype == "response.output_text.delta":
                    delta = getattr(event, "delta", "")
                    if delta:
                        if first_token_time is None:
                            first_token_time = time.perf_counter() - start_time
                        yield IntelligenceChunk(
                            provider=self.name,
                            model_id=model_id,
                            delta_text=delta,
                            response_id=response_id,
                        )

                elif etype == "response.reasoning_summary_text.delta":
                    r_delta = getattr(event, "delta", "")
                    if r_delta:
                        yield IntelligenceChunk(
                            provider=self.name,
                            model_id=model_id,
                            reasoning_summary_delta=r_delta,
                            response_id=response_id,
                        )

                elif etype == "response.output_item.done":
                    item = getattr(event, "item", None)
                    item_type = getattr(item, "type", "")
                    if item_type == "function_call":
                        raw_args = getattr(item, "arguments", "{}") or "{}"
                        try:
                            parsed_args = json.loads(raw_args)
                        except json.JSONDecodeError:
                            parsed_args = {}
                        collected_calls.append(
                            ToolCall(
                                call_id=getattr(item, "call_id", "") or getattr(item, "id", ""),
                                name=getattr(item, "name", ""),
                                arguments=parsed_args if isinstance(parsed_args, dict) else {},
                                raw_arguments=raw_args,
                            )
                        )
                    elif item_type == "message":
                        for part in getattr(item, "content", []) or []:
                            for ann in getattr(part, "annotations", []) or []:
                                if getattr(ann, "type", "") == "url_citation":
                                    url = getattr(ann, "url", "")
                                    title = getattr(ann, "title", "") or url
                                    if url:
                                        collected_citations.append(Citation(title=title, url=url))

                elif etype == "response.completed":
                    resp_obj = getattr(event, "response", None)
                    response_id = getattr(resp_obj, "id", response_id)
                    usage_obj = getattr(resp_obj, "usage", None)
                    total_elapsed = time.perf_counter() - start_time
                    usage = UsageStats(
                        input_tokens=getattr(usage_obj, "input_tokens", 0) or 0,
                        output_tokens=getattr(usage_obj, "output_tokens", 0) or 0,
                        total_tokens=getattr(usage_obj, "total_tokens", 0) or 0,
                        eval_duration_seconds=total_elapsed,
                        ttft_seconds=first_token_time or total_elapsed,
                    )
                    yield IntelligenceChunk(
                        provider=self.name,
                        model_id=model_id,
                        tool_calls=tuple(collected_calls),
                        citations=tuple(collected_citations),
                        finish_reason="completed",
                        response_id=response_id,
                        usage=usage,
                    )

        except (AuthenticationError, PermissionDeniedError) as exc:
            raise ProviderAuthError(self._sanitize_error(exc)) from exc
        except (APIConnectionError, APITimeoutError, RateLimitError) as exc:
            raise ProviderUnavailableError(self._sanitize_error(exc)) from exc
        except Exception as exc:
            msg = self._sanitize_error(exc)
            _logger.error("OpenAI Responses API error: %s", msg)
            raise ProviderUnavailableError(msg) from exc

    def _parse_non_stream_response(
        self,
        resp: Any,
        model_id: str,
        elapsed: float,
    ) -> IntelligenceChunk:
        text = getattr(resp, "output_text", "") or ""
        calls: list[ToolCall] = []
        citations: list[Citation] = []
        for item in getattr(resp, "output", []) or []:
            itype = getattr(item, "type", "")
            if itype == "function_call":
                raw_args = getattr(item, "arguments", "{}") or "{}"
                try:
                    parsed = json.loads(raw_args)
                except json.JSONDecodeError:
                    parsed = {}
                calls.append(
                    ToolCall(
                        call_id=getattr(item, "call_id", "") or getattr(item, "id", ""),
                        name=getattr(item, "name", ""),
                        arguments=parsed if isinstance(parsed, dict) else {},
                        raw_arguments=raw_args,
                    )
                )
            elif itype == "message":
                for part in getattr(item, "content", []) or []:
                    for ann in getattr(part, "annotations", []) or []:
                        if getattr(ann, "type", "") == "url_citation":
                            url = getattr(ann, "url", "")
                            if url:
                                citations.append(Citation(title=getattr(ann, "title", "") or url, url=url))

        usage_obj = getattr(resp, "usage", None)
        usage = UsageStats(
            input_tokens=getattr(usage_obj, "input_tokens", 0) or 0,
            output_tokens=getattr(usage_obj, "output_tokens", 0) or 0,
            total_tokens=getattr(usage_obj, "total_tokens", 0) or 0,
            eval_duration_seconds=elapsed,
            ttft_seconds=elapsed,
        )
        return IntelligenceChunk(
            provider=self.name,
            model_id=model_id,
            delta_text=text,
            tool_calls=tuple(calls),
            citations=tuple(citations),
            finish_reason="completed",
            response_id=getattr(resp, "id", None),
            usage=usage,
        )
