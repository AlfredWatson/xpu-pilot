"""Unified application dependency container for both FastAPI and CLI."""

from __future__ import annotations

from pathlib import Path

from xpu_pilot.configs.global_settings import GlobalSettingsManager
from xpu_pilot.configs.manager import ModelConfigManager
from xpu_pilot.core.crypto import SecretBox
from xpu_pilot.core.logging import setup_app_logger
from xpu_pilot.core.paths import WorkspacePaths, resolve_workspace
from xpu_pilot.db.session import Database
from xpu_pilot.services.container_manager import ContainerManager
from xpu_pilot.services.host_monitor import HostMonitorService
from xpu_pilot.services.host_service import HostService
from xpu_pilot.services.playground import PlaygroundService
from xpu_pilot.services.readiness_poller import ReadinessPoller
from xpu_pilot.services.tunnel_manager import SSHTunnelManager
from xpu_pilot.tasks.engine import TaskEngine


class AppContext:
    """Wires workspace paths, DB, settings, executors, task engine, and domain services."""

    def __init__(self, paths: WorkspacePaths) -> None:
        self.paths = paths
        setup_app_logger(paths.app_log_file)
        self.secret_box = SecretBox(paths.master_key_file)
        self.settings_mgr = GlobalSettingsManager(paths.settings_file, self.secret_box)
        self.settings_mgr.load()
        self.db = Database(paths.db_file)
        self.model_configs = ModelConfigManager(paths.model_configs_dir)
        self.task_engine = TaskEngine(self.db, paths.task_logs_dir)
        self.hosts = HostService(self.db, self.secret_box, self.settings_mgr)
        self.containers = ContainerManager(
            paths=paths,
            db=self.db,
            host_service=self.hosts,
            config_manager=self.model_configs,
            settings_manager=self.settings_mgr,
            task_engine=self.task_engine,
        )
        self.tunnels = SSHTunnelManager(self.hosts)
        self.host_monitor = HostMonitorService(self.hosts, self.settings_mgr, self.tunnels)
        self.readiness = ReadinessPoller(self.db, self.hosts)
        self.playground = PlaygroundService(self.containers, self.tunnels)

    @classmethod
    async def create(cls, workspace: str | Path | None = None) -> AppContext:
        paths = resolve_workspace(workspace)
        ctx = cls(paths)
        await ctx.db.init_schema()
        await ctx.hosts.ensure_local_host()
        return ctx

    async def close(self) -> None:
        await self.host_monitor.stop_all()
        await self.readiness.stop()
        await self.tunnels.close_all()
        await self.hosts.close_all()
        await self.db.close()
