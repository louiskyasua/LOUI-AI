"""Canonical workspace path resolution for Project LOUI."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ProjectPaths:
    """Resolved filesystem paths anchored at the LOUI project root."""

    root: Path
    app_dir: Path
    config_dir: Path
    data_dir: Path
    conversations_dir: Path
    knowledge_dir: Path
    memory_dir: Path
    logs_dir: Path
    models_dir: Path
    offline_models_dir: Path
    plugins_dir: Path
    env_file: Path

    @classmethod
    def from_root(cls, root: Path | None = None) -> ProjectPaths:
        """Build ProjectPaths from an explicit root or auto-detect from package location."""
        resolved_root = (
            Path(root).resolve()
            if root is not None
            else Path(__file__).resolve().parents[2]
        )
        data_dir = resolved_root / "data"
        models_dir = resolved_root / "models"
        return cls(
            root=resolved_root,
            app_dir=resolved_root / "app",
            config_dir=resolved_root / "config",
            data_dir=data_dir,
            conversations_dir=data_dir / "conversations",
            knowledge_dir=data_dir / "knowledge",
            memory_dir=data_dir / "memory",
            logs_dir=resolved_root / "logs",
            models_dir=models_dir,
            offline_models_dir=models_dir / "offline",
            plugins_dir=resolved_root / "plugins",
            env_file=resolved_root / ".env",
        )

    def ensure_runtime_dirs(self) -> None:
        """Create required runtime directories if they do not yet exist."""
        for directory in (
            self.config_dir,
            self.data_dir,
            self.conversations_dir,
            self.knowledge_dir,
            self.memory_dir,
            self.logs_dir,
            self.models_dir,
            self.offline_models_dir,
            self.plugins_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)


def get_paths(root: Path | None = None) -> ProjectPaths:
    """Return resolved ProjectPaths for the workspace."""
    return ProjectPaths.from_root(root=root)
