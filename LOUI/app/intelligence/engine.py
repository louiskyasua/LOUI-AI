"""Provider-routing assistant engine for online and offline LOUI inference."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any

from app.core.config import LouiConfig
from app.core.connectivity import ConnectivityMonitor
from app.core.logging import get_logger
from app.intelligence.types import (
    BaseIntelligenceProvider,
    IntelligenceChunk,
    IntelligenceRequest,
    ProviderAuthError,
    ProviderUnavailableError,
)

_logger = get_logger("intelligence.engine")


class AssistantEngine:
    """Routes requests to OpenAI or Ollama and safely falls back before output begins.

    Tool calls are returned as normalized chunks. This class never executes tools.
    """

    def __init__(
        self,
        config: LouiConfig,
        connectivity: ConnectivityMonitor,
        online_provider: BaseIntelligenceProvider,
        offline_provider: BaseIntelligenceProvider,
    ) -> None:
        self._config = config
        self._connectivity = connectivity
        self._online = online_provider
        self._offline = offline_provider

    def _prefer_online(self, request: IntelligenceRequest | None = None) -> bool:
        if request is not None and request.provider_override == "offline":
            return False
        if request is not None and request.provider_override == "online":
            return True
        return self._config.intelligence.prefer_online and self._connectivity.is_online

    async def stream_generate(
        self,
        request: IntelligenceRequest,
        **kwargs: Any,
    ) -> AsyncIterator[IntelligenceChunk]:
        """Yield one provider's response; never switch providers after output starts."""
        if not self._prefer_online(request):
            async for chunk in self._offline.stream_generate(request, **kwargs):
                yield chunk
            return

        emitted_output = False
        try:
            async for chunk in self._online.stream_generate(request, **kwargs):
                emitted_output = True
                yield chunk
            return
        except (ProviderUnavailableError, ProviderAuthError) as exc:
            # A model override is provider-specific; do not silently reinterpret it
            # as an Ollama model name.
            if emitted_output or request.model_override:
                raise
            if isinstance(exc, ProviderUnavailableError):
                await self._connectivity.report_online_failure(str(exc))
            _logger.warning("Online provider unavailable; falling back to Ollama: %s", exc)

        notice = "Online AI is unavailable; this response is using the local Ollama model."
        received_chunk = False
        async for chunk in self._offline.stream_generate(request, **kwargs):
            received_chunk = True
            if not emitted_output:
                chunk = replace(
                    chunk,
                    capability_notices=(*chunk.capability_notices, notice),
                )
            yield chunk

        if not received_chunk:
            _logger.warning("Offline provider returned no response chunks after fallback.")
