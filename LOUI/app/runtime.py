"""Application runtime composition for the LOUI assistant."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.agent.runner import AgentRunner
from app.memory.store import ConversationMemory
from app.agent.tools import ToolExecutor, ToolRegistry
from app.agent.workspace_tools import register_workspace_tools
from app.agent.computer_file_tools import register_computer_file_tools
from app.agent.desktop_tools import register_desktop_tools
from app.agent.desktop_control_tools import register_desktop_control_tools
from app.agent.system_tools import register_system_tools
from app.agent.browser_tools import register_browser_tools
from app.agent.web_research_tools import register_web_research_tools
from app.agent.page_read_tools import register_page_read_tools
from app.core.config import LouiConfig, load_config
from app.core.connectivity import ConnectivityMonitor
from app.core.events import EventBus
from app.core.paths import ProjectPaths
from app.intelligence.engine import AssistantEngine
from app.integrations.openai.client import OpenAIResponsesProvider
from app.integrations.web.ollama_client import OllamaProvider
from app.security.audit import AuditLogger
from app.security.permissions import PermissionGuard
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
    tool_registry: ToolRegistry
    tool_executor: ToolExecutor
    agent: AgentRunner
    memory: ConversationMemory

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
    """Load configuration and wire providers, safe tools, and the agent loop."""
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

    registry = ToolRegistry()
    register_workspace_tools(registry, paths.root)
    register_computer_file_tools(registry, Path.home())
    register_desktop_tools(registry)
    register_desktop_control_tools(registry, Path.home())
    register_system_tools(registry)
    register_browser_tools(registry)
    register_web_research_tools(registry)
    register_page_read_tools(registry)
    executor = ToolExecutor(
        registry,
        PermissionGuard(
            workspace_root=paths.root,
            require_confirmation_for_tier2=resolved_config.automation.require_confirmation_for_tier2,
        ),
        AuditLogger(
            logs_dir=paths.logs_dir,
            secret_provider=secret_manager.get_registered_secrets,
        ),
    )
    max_steps = (
        resolved_config.intelligence.max_autonomous_steps_online
        if resolved_config.intelligence.prefer_online
        else resolved_config.intelligence.max_autonomous_steps_offline
    )
    memory = ConversationMemory(paths.memory_dir / resolved_config.memory.db_filename)
    agent = AgentRunner(
        engine=engine,
        executor=executor,
        tool_definitions=registry.definitions(),
        max_steps=max_steps,
    )

    return LouiRuntime(
        paths=paths,
        config=resolved_config,
        secrets=secret_manager,
        connectivity=connectivity,
        online_provider=online_provider,
        offline_provider=offline_provider,
        engine=engine,
        tool_registry=registry,
        tool_executor=executor,
        agent=agent,
        memory=memory,
    )
