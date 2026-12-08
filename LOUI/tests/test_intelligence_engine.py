"""Tests for online/offline provider routing and safe fallback behavior."""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import pytest

from app.core.config import load_config
from app.core.paths import ProjectPaths
from app.intelligence.engine import AssistantEngine
from app.intelligence.types import (
    ChatMessage,
    IntelligenceChunk,
    IntelligenceRequest,
    ModelCapabilities,
    ProviderAuthError,
    ProviderUnavailableError,
)


class FakeConnectivity:
    def __init__(self, is_online: bool = True) -> None:
        self.is_online = is_online
        self.failures: list[str] = []

    async def report_online_failure(self, error: str) -> bool:
        self.failures.append(error)
        self.is_online = False
        return True


class FakeProvider:
    def __init__(self, name: str, chunks: list[IntelligenceChunk] | None = None, error: Exception | None = None):
        self._name = name
        self.chunks = chunks or []
        self.error = error
        self.calls = 0

    @property
    def name(self) -> str:
        return self._name

    def get_capabilities(self, model_id: str) -> ModelCapabilities:
        return ModelCapabilities(model_id=model_id, provider=self.name, is_local=self.name == "ollama")

    async def health_check(self) -> bool:
        return self.error is None

    async def stream_generate(self, request: IntelligenceRequest, **kwargs: Any) -> AsyncIterator[IntelligenceChunk]:
        self.calls += 1
        if self.error is not None:
            raise self.error
        for chunk in self.chunks:
            yield chunk


def _chunk(provider: str, text: str) -> IntelligenceChunk:
    return IntelligenceChunk(provider=provider, model_id="test-model", delta_text=text)


def _engine(online: FakeProvider, offline: FakeProvider, *, is_online: bool = True, prefer_online: bool = True):
    config = load_config(ProjectPaths.from_root())
    config.intelligence.prefer_online = prefer_online
    connectivity = FakeConnectivity(is_online)
    return AssistantEngine(config, connectivity, online, offline), connectivity


@pytest.mark.asyncio
async def test_uses_online_provider_when_preferred_and_connected() -> None:
    online = FakeProvider("openai", [_chunk("openai", "hello")])
    offline = FakeProvider("ollama", [_chunk("ollama", "local")])
    engine, _ = _engine(online, offline)

    result = [chunk async for chunk in engine.stream_generate(
        IntelligenceRequest(messages=[ChatMessage(role="user", content="Hi")])
    )]

    assert [chunk.delta_text for chunk in result] == ["hello"]
    assert online.calls == 1
    assert offline.calls == 0


@pytest.mark.asyncio
async def test_uses_offline_when_disconnected_or_online_not_preferred() -> None:
    for is_online, prefer_online in ((False, True), (True, False)):
        online = FakeProvider("openai", [_chunk("openai", "cloud")])
        offline = FakeProvider("ollama", [_chunk("ollama", "local")])
        engine, _ = _engine(online, offline, is_online=is_online, prefer_online=prefer_online)

        result = [chunk async for chunk in engine.stream_generate(
            IntelligenceRequest(messages=[ChatMessage(role="user", content="Hi")])
        )]

        assert [chunk.delta_text for chunk in result] == ["local"]
        assert online.calls == 0
        assert offline.calls == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [ProviderUnavailableError("network down"), ProviderAuthError("missing key")])
async def test_falls_back_to_ollama_before_any_online_output(error: Exception) -> None:
    online = FakeProvider("openai", error=error)
    offline = FakeProvider("ollama", [_chunk("ollama", "local answer")])
    engine, connectivity = _engine(online, offline)

    result = [chunk async for chunk in engine.stream_generate(
        IntelligenceRequest(messages=[ChatMessage(role="user", content="Hi")])
    )]

    assert result[0].delta_text == "local answer"
    assert any("using the local Ollama model" in n for n in result[0].capability_notices)
    assert offline.calls == 1
    if isinstance(error, ProviderUnavailableError):
        assert connectivity.failures == ["network down"]
    else:
        assert connectivity.failures == []


@pytest.mark.asyncio
async def test_does_not_switch_provider_after_online_output_started() -> None:
    class PartialThenFail(FakeProvider):
        async def stream_generate(self, request: IntelligenceRequest, **kwargs: Any) -> AsyncIterator[IntelligenceChunk]:
            self.calls += 1
            yield _chunk("openai", "partial")
            raise ProviderUnavailableError("connection lost mid-stream")

    online = PartialThenFail("openai")
    offline = FakeProvider("ollama", [_chunk("ollama", "must not appear")])
    engine, _ = _engine(online, offline)

    iterator = engine.stream_generate(IntelligenceRequest(messages=[ChatMessage(role="user", content="Hi")]))
    assert (await anext(iterator)).delta_text == "partial"
    with pytest.raises(ProviderUnavailableError, match="mid-stream"):
        await anext(iterator)
    assert offline.calls == 0


@pytest.mark.asyncio
async def test_model_override_does_not_trigger_cross_provider_fallback() -> None:
    online = FakeProvider("openai", error=ProviderUnavailableError("offline"))
    offline = FakeProvider("ollama", [_chunk("ollama", "local")])
    engine, _ = _engine(online, offline)

    with pytest.raises(ProviderUnavailableError):
        _ = [chunk async for chunk in engine.stream_generate(
            IntelligenceRequest(
                messages=[ChatMessage(role="user", content="Hi")],
                model_override="specific-online-model",
            )
        )]
    assert offline.calls == 0


@pytest.mark.asyncio
async def test_explicit_ollama_selection_uses_local_provider_while_online() -> None:
    online = FakeProvider("openai", [_chunk("openai", "cloud")])
    offline = FakeProvider("ollama", [_chunk("ollama", "local chat")])
    engine, _ = _engine(online, offline, is_online=True, prefer_online=True)

    result = [chunk async for chunk in engine.stream_generate(
        IntelligenceRequest(
            messages=[ChatMessage(role="user", content="I'm bored, let's chat")],
            provider_override="offline",
        )
    )]

    assert [chunk.delta_text for chunk in result] == ["local chat"]
    assert online.calls == 0
    assert offline.calls == 1


@pytest.mark.asyncio
async def test_explicit_online_selection_uses_online_provider() -> None:
    online = FakeProvider("openai", [_chunk("openai", "cloud")])
    offline = FakeProvider("ollama", [_chunk("ollama", "local")])
    engine, _ = _engine(online, offline, is_online=False, prefer_online=False)

    result = [chunk async for chunk in engine.stream_generate(
        IntelligenceRequest(
            messages=[ChatMessage(role="user", content="Research this")],
            provider_override="online",
        )
    )]

    assert [chunk.delta_text for chunk in result] == ["cloud"]
    assert online.calls == 1
    assert offline.calls == 0
