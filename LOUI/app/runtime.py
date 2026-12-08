"""Application runtime composition for the LOUI assistant."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.core.config import LouiConfig, load_config
from app.core.connectivity import ConnectivityMonitor
from app.core.events import EventBus
from app.core.paths import ProjectPaths
from app.intelligence.engine import AssistantEngine
from app.integrations.openai.client import OpenAIResponsesProvider
from app.integrations.web.ollama_client import OllamaProvider
from app.security.secrets import SecretManager


@dataclass
class LouiRuntime:
    """Ready-to-use LOUI components and their lifecycle."""

    paths: ProjectPaths
    config: LouiConfig
    secrets: SecretManager
    connectivity: ConnectivityMonitor
    online_provider: OpenAIResponsesProvider
    offline_provider: OllamaProvider
    engine: AssistantEngine

    def start(self) -> None:
        """Start background connectivity checks inside the running event loop."""
        self.connectivity.start_background_polling()

    async def stop(self) -> None:
        """Stop background tasks cleanly before application shutdown."""
        await self.connectivity.stop_background_polling()


def create_runtime(
    root: Path | None = None,
    *,
    config: LouiConfig | None = None,
    secrets: SecretManager | None = None,
    event_bus: EventBus | None = None,
) -> LouiRuntime:
    """Load configuration and wire the online/offline assistant providers."""
    paths = ProjectPaths.from_root(root)
    paths.ensure_runtime_dirs()
    resolved_config = config or load_config(paths)
    secret_manager = secrets or SecretManager(env_file=paths.env_file)

    connectivity = ConnectivityMonitor(
        config=resolved_config.connectivity,
        ollama_base_url=resolved_config.models.offline.base_url,
        event_bus=event_bus,
    )
    online_provider = OpenAIResponsesProvider(
        config=resolved_config,
        secret_manager=secret_manager,
    )
    offline_provider = OllamaProvider(config=resolved_config)
    engine = AssistantEngine(
        config=resolved_config,
        connectivity=connectivity,
        online_provider=online_provider,
        offline_provider=offline_provider,
    )

    return LouiRuntime(
        paths=paths,
        config=resolved_config,
        secrets=secret_manager,
        connectivity=connectivity,
        online_provider=online_provider,
        offline_provider=offline_provider,
        engine=engine,
    )
