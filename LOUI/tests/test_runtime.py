"""Tests for LOUI runtime composition and lifecycle wiring."""

from app.core.paths import ProjectPaths
from app.intelligence.engine import AssistantEngine
from app.integrations.openai.client import OpenAIResponsesProvider
from app.integrations.web.ollama_client import OllamaProvider
from app.runtime import create_runtime
from app.security.secrets import SecretManager


def test_create_runtime_wires_configured_providers(tmp_path) -> None:
    runtime = create_runtime(tmp_path)

    assert runtime.paths == ProjectPaths.from_root(tmp_path)
    assert runtime.paths.config_dir.is_dir()
    assert isinstance(runtime.secrets, SecretManager)
    assert isinstance(runtime.online_provider, OpenAIResponsesProvider)
    assert isinstance(runtime.offline_provider, OllamaProvider)
    assert isinstance(runtime.engine, AssistantEngine)
    assert runtime.tool_registry.names() == (
        "create_project_file",
        "list_project_files",
        "read_project_file",
        "list_computer_roots",
        "list_computer_files",
        "read_computer_file",
        "write_computer_file",
        "move_computer_file",
        "delete_computer_file",
        "launch_application",
        "open_computer_location",
        "find_computer_files",
        "get_active_window",
        "get_system_status",
        "open_website",
        "search_public_web",
        "read_public_webpage",
    )
    assert runtime.agent is not None
    assert runtime.connectivity.status().ollama_reachable is False


def test_create_runtime_accepts_injected_config_and_secrets(tmp_path) -> None:
    from app.core.config import LouiConfig

    config = LouiConfig()
    secrets = SecretManager(load_env=False)
    runtime = create_runtime(tmp_path, config=config, secrets=secrets)

    assert runtime.config is config
    assert runtime.secrets is secrets
    assert runtime.connectivity._ollama_base_url == config.models.offline.base_url
