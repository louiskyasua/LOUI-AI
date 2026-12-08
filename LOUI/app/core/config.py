"""Typed configuration loader for Project LOUI (YAML + environment overrides)."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

from app.core.paths import ProjectPaths, get_paths


class AppSectionConfig(BaseModel):
    name: str = "LOUI"
    pronunciation: str = "Louie"
    version: str = "0.1.0"
    environment: str = "development"


class LoggingConfig(BaseModel):
    level: str = "INFO"
    max_bytes: int = 5_242_880
    backup_count: int = 5
    redact_secrets: bool = True


class ConnectivityConfig(BaseModel):
    probe_interval_seconds: float = 15.0
    probe_timeout_seconds: float = 3.0
    failure_threshold: int = 2
    recovery_threshold: int = 2
    force_offline: bool = False


class IntelligenceConfig(BaseModel):
    prefer_online: bool = True
    default_reasoning_effort: str = "medium"
    max_autonomous_steps_online: int = 8
    max_autonomous_steps_offline: int = 3
    stream_responses: bool = True


class VoiceConfig(BaseModel):
    enabled: bool = False
    continuous_listening: bool = False
    wake_word: str = "Jarvis"
    wake_word_backend: str = "auto"
    wake_word_threshold: float = 0.5
    stt_model: str = "base.en"
    stt_compute_type: str = "int8"
    stt_cpu_threads: int = 4
    stt_beam_size: int = 1
    stt_idle_unload_seconds: int = 180
    tts_engine: str = "kokoro"
    tts_voice: str = "am_michael"
    tts_speed: float = 1.05
    barge_in_enabled: bool = True
    acoustic_profile: str = "speakers"


class MemoryConfig(BaseModel):
    db_filename: str = "loui.db"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_idle_unload_seconds: int = 300
    top_k_retrieval: int = 6
    encrypt_sensitive_dpapi: bool = True
    allow_local_only_memories: bool = True


class VisionConfig(BaseModel):
    max_capture_width: int = 1600
    max_capture_height: int = 900
    include_uia_tree: bool = True
    offline_ocr_backend: str = "auto"
    ocr_idle_unload_seconds: int = 180
    allow_on_demand_offline_vlm: bool = True


class AutomationConfig(BaseModel):
    require_confirmation_for_tier2: bool = True
    prefer_recycle_bin: bool = True
    browser_headless: bool = False


class HardwareConfig(BaseModel):
    target_profile: str = "elitebook_830_g6"
    max_combined_ai_ram_gb: float = 7.5
    min_system_free_ram_gb: float = 2.5
    max_offline_disk_gb: float = 15.0
    cpu_inference_threads: int = 4


class UIConfig(BaseModel):
    theme: str = "jarvis_dark_navy"
    accent_primary: str = "#00D4FF"
    accent_secondary: str = "#0077FF"
    background_primary: str = "#060A14"
    background_secondary: str = "#0B1324"
    global_hotkey: str = "ctrl+shift+space"
    minimize_to_tray: bool = True


class OnlineModelTier(BaseModel):
    model: str
    supports_vision: bool = True
    supports_tools: bool = True
    supports_web_search: bool = True
    supports_reasoning: bool = True
    max_context_tokens: int = 400_000


class OnlineModelsConfig(BaseModel):
    provider: str = "openai_responses"
    default_model: str = "gpt-6.2-sol"
    tiers: dict[str, OnlineModelTier] = Field(default_factory=dict)


class OfflineCandidateModel(BaseModel):
    id: str
    role: str
    quant: str = "Q4_K_M"
    approx_ram_gb: float
    supports_vision: bool = False
    supports_tools: bool = False


class OfflineModelsConfig(BaseModel):
    provider: str = "ollama"
    base_url: str = "http://127.0.0.1:11434"
    keep_alive_when_online: str = "0s"
    keep_alive_when_offline: str = "10m"
    default_num_ctx: int = 4096
    fallback_num_ctx: int = 2048
    default_model: str = "qwen3:8b"
    fallback_light_model: str = "phi4-mini"
    default_vision_model: str = "qwen3.5:4b"
    candidates: list[OfflineCandidateModel] = Field(default_factory=list)


class ModelsRegistryConfig(BaseModel):
    online: OnlineModelsConfig = Field(default_factory=OnlineModelsConfig)
    offline: OfflineModelsConfig = Field(default_factory=OfflineModelsConfig)


class LouiConfig(BaseModel):
    """Top-level validated configuration (never stores API keys or secrets)."""

    app: AppSectionConfig = Field(default_factory=AppSectionConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)
    connectivity: ConnectivityConfig = Field(default_factory=ConnectivityConfig)
    intelligence: IntelligenceConfig = Field(default_factory=IntelligenceConfig)
    voice: VoiceConfig = Field(default_factory=VoiceConfig)
    memory: MemoryConfig = Field(default_factory=MemoryConfig)
    vision: VisionConfig = Field(default_factory=VisionConfig)
    automation: AutomationConfig = Field(default_factory=AutomationConfig)
    hardware: HardwareConfig = Field(default_factory=HardwareConfig)
    ui: UIConfig = Field(default_factory=UIConfig)
    models: ModelsRegistryConfig = Field(default_factory=ModelsRegistryConfig)


def _deep_merge(base: dict[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, Mapping) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _load_yaml_dict(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as handle:
        loaded = yaml.safe_load(handle)
    if loaded is None:
        return {}
    if not isinstance(loaded, dict):
        raise ValueError(f"Expected YAML mapping in {path}, got {type(loaded).__name__}")
    return loaded


def _apply_env_overrides(data: dict[str, Any]) -> dict[str, Any]:
    """Apply safe non-secret LOUI_* environment variable overrides."""
    updated = dict(data)
    if env_level := os.environ.get("LOUI_LOG_LEVEL"):
        updated.setdefault("logging", {})["level"] = env_level
    if env_offline := os.environ.get("LOUI_FORCE_OFFLINE"):
        updated.setdefault("connectivity", {})["force_offline"] = env_offline.lower() in (
            "1",
            "true",
            "yes",
        )
    if env_ollama := os.environ.get("LOUI_OLLAMA_URL"):
        updated.setdefault("models", {}).setdefault("offline", {})["base_url"] = env_ollama
    return updated


def load_config(paths: ProjectPaths | None = None) -> LouiConfig:
    """Load default.yaml, models.yaml, optional user.yaml, and safe env overrides."""
    resolved = paths or get_paths()
    default_data = _load_yaml_dict(resolved.config_dir / "default.yaml")
    models_data = _load_yaml_dict(resolved.config_dir / "models.yaml")
    user_data = _load_yaml_dict(resolved.config_dir / "user.yaml")

    combined: dict[str, Any] = _deep_merge(default_data, {"models": models_data} if models_data else {})
    if user_data:
        combined = _deep_merge(combined, user_data)
    combined = _apply_env_overrides(combined)

    return LouiConfig.model_validate(combined)
