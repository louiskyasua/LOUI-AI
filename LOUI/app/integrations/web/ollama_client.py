"""Local Ollama HTTP integration with model unloading and real performance metrics."""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

import httpx

from app.core.config import LouiConfig
from app.core.logging import get_logger
from app.intelligence.types import (
    BaseIntelligenceProvider,
    ChatMessage,
    IntelligenceChunk,
    IntelligenceRequest,
    ModelCapabilities,
    ProviderUnavailableError,
    ToolCall,
    UsageStats,
)

_logger = get_logger("integrations.ollama")

_BYTES_PER_GB = 1024**3


@dataclass(frozen=True)
class OllamaModelInfo:
    """Installed local Ollama model metadata."""

    name: str
    size_gb: float
    family: str = ""
    parameter_size: str = ""
    quantization_level: str = ""


@dataclass(frozen=True)
class OllamaRunningModel:
    """Currently loaded model in Ollama memory from /api/ps."""

    name: str
    size_gb: float
    size_vram_gb: float


class OllamaProvider(BaseIntelligenceProvider):
    """Offline intelligence provider communicating with local Ollama REST API."""

    def __init__(
        self,
        config: LouiConfig,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._config = config
        self._base_url = config.models.offline.base_url.rstrip("/")
        self._transport = transport

    @property
    def name(self) -> str:
        return "ollama"

    def _client(self, timeout: float = 120.0) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self._base_url,
            timeout=timeout,
            transport=self._transport,
        )

    def get_capabilities(self, model_id: str) -> ModelCapabilities:
        for cand in self._config.models.offline.candidates:
            if cand.id == model_id:
                return ModelCapabilities(
                    model_id=model_id,
                    provider=self.name,
                    is_local=True,
                    supports_streaming=True,
                    supports_tools=cand.supports_tools,
                    supports_vision=cand.supports_vision,
                    supports_web_search=False,
                    supports_reasoning=False,
                    max_context_tokens=self._config.models.offline.default_num_ctx,
                )
        return ModelCapabilities(
            model_id=model_id,
            provider=self.name,
            is_local=True,
            supports_streaming=True,
            supports_tools=True,
            supports_vision=False,
            supports_web_search=False,
            supports_reasoning=False,
            max_context_tokens=self._config.models.offline.default_num_ctx,
        )

    async def health_check(self) -> bool:
        try:
            async with self._client(timeout=2.5) as client:
                resp = await client.get("/api/tags")
                resp.raise_for_status()
                return True
        except Exception:
            return False

    async def list_installed_models(self) -> list[OllamaModelInfo]:
        try:
            async with self._client(timeout=5.0) as client:
                resp = await client.get("/api/tags")
                resp.raise_for_status()
                data = resp.json()
        except Exception as exc:
            raise ProviderUnavailableError(f"Ollama unreachable at {self._base_url}: {exc}") from exc

        models: list[OllamaModelInfo] = []
        for item in data.get("models", []):
            details = item.get("details") or {}
            models.append(
                OllamaModelInfo(
                    name=item.get("name", ""),
                    size_gb=round((item.get("size", 0) or 0) / _BYTES_PER_GB, 3),
                    family=details.get("family", ""),
                    parameter_size=details.get("parameter_size", ""),
                    quantization_level=details.get("quantization_level", ""),
                )
            )
        return models

    async def list_running_models(self) -> list[OllamaRunningModel]:
        try:
            async with self._client(timeout=3.0) as client:
                resp = await client.get("/api/ps")
                resp.raise_for_status()
                data = resp.json()
        except Exception:
            return []

        running: list[OllamaRunningModel] = []
        for item in data.get("models", []):
            running.append(
                OllamaRunningModel(
                    name=item.get("name", ""),
                    size_gb=round((item.get("size", 0) or 0) / _BYTES_PER_GB, 3),
                    size_vram_gb=round((item.get("size_vram", 0) or 0) / _BYTES_PER_GB, 3),
                )
            )
        return running

    async def unload_model(self, model_id: str) -> bool:
        """Immediately unload a model from Ollama memory via keep_alive=0."""
        try:
            async with self._client(timeout=10.0) as client:
                resp = await client.post(
                    "/api/generate",
                    json={"model": model_id, "keep_alive": 0, "prompt": ""},
                )
                return resp.status_code == 200
        except Exception as exc:
            _logger.debug("Unload check for '%s' ignored: %s", model_id, exc)
            return False

    async def unload_all_running(self) -> list[str]:
        """Unload every currently resident Ollama model."""
        running = await self.list_running_models()
        unloaded: list[str] = []
        for model in running:
            if await self.unload_model(model.name):
                unloaded.append(model.name)
        return unloaded

    @staticmethod
    def _decode_json_object(raw: str, source: str) -> dict[str, Any]:
        """Decode an Ollama JSON payload and reject malformed response shapes."""
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, TypeError) as exc:
            raise ProviderUnavailableError(
                f"Ollama returned invalid JSON in {source}."
            ) from exc
        if not isinstance(data, dict):
            raise ProviderUnavailableError(
                f"Ollama returned an unexpected JSON value in {source}."
            )
        return data

    def _build_messages(self, request: IntelligenceRequest) -> list[dict[str, Any]]:
        msgs: list[dict[str, Any]] = []
        if request.instructions:
            msgs.append({"role": "system", "content": request.instructions})

        for msg in request.messages:
            entry: dict[str, Any] = {"role": msg.role, "content": msg.content}
            if msg.image_base64:
                entry["images"] = list(msg.image_base64)
            if msg.role == "tool" and msg.name:
                entry["tool_name"] = msg.name
            if msg.tool_calls:
                entry["tool_calls"] = [
                    {
                        "function": {
                            "name": call.name,
                            "arguments": call.arguments,
                        }
                    }
                    for call in msg.tool_calls
                ]
            msgs.append(entry)
        return msgs

    def _build_tools(self, request: IntelligenceRequest) -> list[dict[str, Any]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.parameters,
                },
            }
            for tool in request.tools
        ]

    async def stream_generate(
        self,
        request: IntelligenceRequest,
        **kwargs: Any,
    ) -> AsyncIterator[IntelligenceChunk]:
        off_cfg = self._config.models.offline
        model_id = request.model_override or (
            off_cfg.default_vision_model if request.require_vision else off_cfg.default_model
        )
        num_ctx = int(kwargs.get("num_ctx", off_cfg.default_num_ctx))
        keep_alive = str(kwargs.get("keep_alive", off_cfg.keep_alive_when_offline))
        caps = self.get_capabilities(model_id)

        notices: list[str] = []
        if request.enable_web_search:
            notices.append("Offline mode active: live web_search is unavailable.")

        payload: dict[str, Any] = {
            "model": model_id,
            "messages": self._build_messages(request),
            "stream": request.stream,
            "keep_alive": keep_alive,
            "options": {
                "num_ctx": num_ctx,
                "num_thread": self._config.hardware.cpu_inference_threads,
            },
        }
        if request.temperature is not None:
            payload["options"]["temperature"] = request.temperature
        if request.max_output_tokens is not None:
            payload["options"]["num_predict"] = request.max_output_tokens
        if request.tools and caps.supports_tools:
            payload["tools"] = self._build_tools(request)

        start_time = time.perf_counter()
        first_token_time: float | None = None

        try:
            async with self._client(timeout=180.0) as client:
                if not request.stream:
                    resp = await client.post("/api/chat", json=payload)
                    resp.raise_for_status()
                    data = self._decode_json_object(resp.text, "chat response")
                    elapsed = time.perf_counter() - start_time
                    yield self._parse_final_chunk(data, model_id, elapsed, elapsed, tuple(notices))
                    return

                async with client.stream("POST", "/api/chat", json=payload) as resp:
                    resp.raise_for_status()
                    collected_calls: list[ToolCall] = []
                    async for raw_line in resp.aiter_lines():
                        if not raw_line:
                            continue
                        data = self._decode_json_object(raw_line, "stream")
                        msg = data.get("message") or {}
                        delta = msg.get("content") or ""

                        for tc in msg.get("tool_calls") or []:
                            fn = tc.get("function") or {}
                            args = fn.get("arguments") or {}
                            if isinstance(args, str):
                                try:
                                    args = json.loads(args)
                                except json.JSONDecodeError:
                                    args = {}
                            collected_calls.append(
                                ToolCall(
                                    call_id=f"call_{uuid4().hex[:12]}",
                                    name=fn.get("name", ""),
                                    arguments=args if isinstance(args, dict) else {},
                                    raw_arguments=json.dumps(args),
                                )
                            )

                        if delta:
                            if first_token_time is None:
                                first_token_time = time.perf_counter() - start_time
                            yield IntelligenceChunk(
                                provider=self.name,
                                model_id=model_id,
                                delta_text=delta,
                                is_offline=True,
                                capability_notices=tuple(notices),
                            )
                            notices.clear()  # Emit notices only once.

                        if data.get("done"):
                            eval_ns = data.get("eval_duration", 0) or 0
                            eval_sec = (
                                eval_ns / 1_000_000_000
                                if eval_ns > 0
                                else (time.perf_counter() - start_time)
                            )
                            usage = UsageStats(
                                input_tokens=data.get("prompt_eval_count", 0) or 0,
                                output_tokens=data.get("eval_count", 0) or 0,
                                total_tokens=(data.get("prompt_eval_count", 0) or 0)
                                + (data.get("eval_count", 0) or 0),
                                eval_duration_seconds=eval_sec,
                                ttft_seconds=first_token_time or (time.perf_counter() - start_time),
                            )
                            yield IntelligenceChunk(
                                provider=self.name,
                                model_id=model_id,
                                tool_calls=tuple(collected_calls),
                                finish_reason=data.get("done_reason", "stop"),
                                usage=usage,
                                is_offline=True,
                                capability_notices=tuple(notices),
                            )
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(f"Ollama request failed: {exc}") from exc

    def _parse_final_chunk(
        self,
        data: dict[str, Any],
        model_id: str,
        elapsed: float,
        ttft: float,
        notices: tuple[str, ...],
    ) -> IntelligenceChunk:
        msg = data.get("message") or {}
        calls: list[ToolCall] = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function") or {}
            raw_args = fn.get("arguments") or {}
            if isinstance(raw_args, str):
                try:
                    args = json.loads(raw_args)
                except json.JSONDecodeError:
                    args = {}
            else:
                args = raw_args
            calls.append(
                ToolCall(
                    call_id=f"call_{uuid4().hex[:12]}",
                    name=fn.get("name", ""),
                    arguments=args if isinstance(args, dict) else {},
                    raw_arguments=raw_args if isinstance(raw_args, str) else json.dumps(raw_args),
                )
            )
        eval_ns = data.get("eval_duration", 0) or 0
        eval_sec = eval_ns / 1_000_000_000 if eval_ns > 0 else elapsed
        usage = UsageStats(
            input_tokens=data.get("prompt_eval_count", 0) or 0,
            output_tokens=data.get("eval_count", 0) or 0,
            total_tokens=(data.get("prompt_eval_count", 0) or 0) + (data.get("eval_count", 0) or 0),
            eval_duration_seconds=eval_sec,
            ttft_seconds=ttft,
        )
        return IntelligenceChunk(
            provider=self.name,
            model_id=model_id,
            delta_text=msg.get("content", ""),
            tool_calls=tuple(calls),
            finish_reason=data.get("done_reason", "stop"),
            usage=usage,
            is_offline=True,
            capability_notices=notices,
        )
