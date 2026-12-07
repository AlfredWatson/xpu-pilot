"""Workspace directory resolution and initialization."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class WorkspacePaths:
    """Resolved paths for xpu-pilot configuration, resources, database, and logs."""

    root: Path

    @property
    def configs_dir(self) -> Path:
        return self.root / "configs"

    @property
    def settings_file(self) -> Path:
        return self.configs_dir / "settings.yaml"

    @property
    def model_configs_dir(self) -> Path:
        return self.configs_dir / "models"

    @property
    def resources_dir(self) -> Path:
        return self.root / "resources"

    @property
    def images_cache_dir(self) -> Path:
        return self.resources_dir / "images"

    @property
    def models_cache_dir(self) -> Path:
        return self.resources_dir / "models"

    @property
    def data_dir(self) -> Path:
        return self.root / "data"

    @property
    def db_file(self) -> Path:
        return self.data_dir / "xpu_pilot.db"

    @property
    def master_key_file(self) -> Path:
        return self.data_dir / ".master.key"

    @property
    def logs_dir(self) -> Path:
        return self.root / "logs"

    @property
    def app_log_file(self) -> Path:
        return self.logs_dir / "app.log"

    @property
    def task_logs_dir(self) -> Path:
        return self.logs_dir / "tasks"

    @property
    def container_logs_dir(self) -> Path:
        return self.logs_dir / "containers"

    def ensure_dirs(self) -> None:
        """Create all required workspace subdirectories if they do not exist."""
        for directory in (
            self.configs_dir,
            self.model_configs_dir,
            self.resources_dir,
            self.images_cache_dir,
            self.models_cache_dir,
            self.data_dir,
            self.logs_dir,
            self.task_logs_dir,
            self.container_logs_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)


def resolve_workspace(workspace: str | Path | None = None) -> WorkspacePaths:
    """Resolve workspace root from argument, XPU_PILOT_HOME, or current working directory."""
    if workspace is not None:
        root = Path(workspace).expanduser().resolve()
    elif env_home := os.environ.get("XPU_PILOT_HOME"):
        root = Path(env_home).expanduser().resolve()
    else:
        root = Path.cwd().resolve()
    paths = WorkspacePaths(root=root)
    paths.ensure_dirs()
    return paths
