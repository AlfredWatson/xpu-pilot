"""Container lifecycle orchestration, pre-flight conflict checks, label reconciliation, and log archival."""

from __future__ import annotations

import json
import logging
import shlex
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select

from xpu_pilot.configs.global_settings import GlobalSettingsManager
from xpu_pilot.configs.manager import ModelConfigManager
from xpu_pilot.configs.model_schema import ResolvedLaunchSpec
from xpu_pilot.configs.renderer import DockerCommandRenderer
from xpu_pilot.core.paths import WorkspacePaths
from xpu_pilot.db.models import ManagedContainer
from xpu_pilot.db.session import Database
from xpu_pilot.models_hub.downloader import HubDownloader
from xpu_pilot.models_hub.pipeline import ensure_model_weights_on_host
from xpu_pilot.models_hub.scanner import scan_host_model_weights
from xpu_pilot.oci.puller import OCIRegistryPuller
from xpu_pilot.pipelines.image_fallback import ImagePreparePolicy, ensure_image_on_host
from xpu_pilot.probe.schemas import HostProbeSnapshot
from xpu_pilot.services.host_service import HostService
from xpu_pilot.tasks.engine import TaskContext, TaskEngine

_APP_LOG = logging.getLogger("xpu_pilot.containers")


class ContainerManager:
    """Manages launching, reconciling, stopping, restarting, deleting, and archiving logs for model containers."""

    def __init__(
        self,
        *,
        paths: WorkspacePaths,
        db: Database,
        host_service: HostService,
        config_manager: ModelConfigManager,
        settings_manager: GlobalSettingsManager,
        task_engine: TaskEngine,
    ) -> None:
        self._paths = paths
        self._db = db
        self._hosts = host_service
        self._configs = config_manager
        self._settings_mgr = settings_manager
        self._tasks = task_engine

    def _build_puller(self) -> OCIRegistryPuller:
        settings = self._settings_mgr.load()
        auth_map: dict[str, tuple[str, str, bool]] = {}
        for a in settings.registry_auths:
            pwd = self._settings_mgr.get_registry_password(a) or ""
            auth_map[a.registry] = (a.username, pwd, a.insecure)
        return OCIRegistryPuller(
            proxy_url=settings.proxy_url,
            registry_mirrors=settings.registry_mirrors,
            registry_auths=auth_map,
        )

    def _build_downloader(self) -> HubDownloader:
        settings = self._settings_mgr.load()
        return HubDownloader(
            proxy_url=settings.proxy_url,
            hf_endpoint=settings.hf_endpoint,
            hf_token=self._settings_mgr.get_decrypted_hf_token(settings),
            modelscope_endpoint=settings.modelscope_endpoint,
            modelscope_token=self._settings_mgr.get_decrypted_ms_token(settings),
        )

    async def preflight_check(
        self,
        host_id: str,
        spec: ResolvedLaunchSpec,
    ) -> dict[str, Any]:
        """Check port conflicts, XPU occupancy, image presence, and weight availability."""
        snapshot = await self._hosts.probe_and_save(host_id)
        warnings: list[str] = []
        blocking_errors: list[str] = []

        if not snapshot.docker.daemon_running:
            blocking_errors.append(f"Docker daemon is not running on {host_id}: {snapshot.docker.error or ''}")

        # Port conflict check against existing containers
        for c in snapshot.docker.running_containers:
            if spec.host_port in c.ports and "up" in c.status.lower():
                blocking_errors.append(
                    f"Host port {spec.host_port} is already in use by container '{c.name}' ({c.image})"
                )

        # Device conflict check against managed containers
        async with self._db.session() as session:
            stmt = select(ManagedContainer).where(
                ManagedContainer.host_id == host_id,
                ManagedContainer.container_status == "running",
            )
            running_managed = (await session.execute(stmt)).scalars().all()
            for mc in running_managed:
                used_devs: set[int] = set(json.loads(mc.device_ids_json or "[]"))
                overlap = used_devs & set(spec.device_ids)
                if overlap:
                    warnings.append(
                        f"XPU device(s) {sorted(overlap)} already allocated to running instance "
                        f"'{mc.container_name}' ({mc.model_id})"
                    )

        # Weight presence check
        host_row = await self._hosts.get_host(host_id)
        model_roots = json.loads(host_row.model_root_dirs_json or "[]")
        executor = await self._hosts.get_executor(host_id)
        scanned = await scan_host_model_weights(executor, model_roots)
        weight_path = next((w.full_path for w in scanned if w.name == spec.source.default_dir_name), None)
        if not weight_path:
            warnings.append(
                f"Model weights '{spec.source.default_dir_name}' not found on {host_id}; "
                "will attempt remote pull or local sync if auto-prepare is enabled."
            )

        image_present = any(img.full_ref == spec.image for img in snapshot.docker.images)
        if not image_present:
            warnings.append(
                f"Image '{spec.image}' not present on {host_id}; "
                "will try remote pull and fall back to local cross-arch cache/upload."
            )

        return {
            "ok": len(blocking_errors) == 0,
            "blocking_errors": blocking_errors,
            "warnings": warnings,
            "image_present": image_present,
            "weight_path": weight_path,
            "target_platform": snapshot.docker.oci_platform or snapshot.system.oci_platform,
        }

    async def launch_async(
        self,
        *,
        host_id: str,
        model_id: str,
        platform_key: str,
        profile_name: str,
        override_device_ids: list[int] | None = None,
        override_host_port: int | None = None,
        auto_prepare_weights: bool = True,
        preferred_hub: str = "modelscope",
    ) -> str:
        """Submit an async launch task (image fallback + weight prep + docker run)."""
        spec = self._configs.resolve_profile(
            model_id,
            platform_key,
            profile_name,
            override_device_ids=override_device_ids,
            override_host_port=override_host_port,
        )
        host_row = await self._hosts.get_host(host_id)

        async def _run_launch(ctx: TaskContext) -> dict[str, Any]:
            await ctx.report(stage="preflight", progress_pct=2.0, message="Running pre-flight checks...")
            preflight = await self.preflight_check(host_row.id, spec)
            if not preflight["ok"]:
                raise RuntimeError("; ".join(preflight["blocking_errors"]))

            executor = await self._hosts.get_executor(host_row.id)
            settings = self._settings_mgr.load()
            snapshot = HostProbeSnapshot.model_validate(
                json.loads(host_row.probe_snapshot_json)
            ) if host_row.probe_snapshot_json else await self._hosts.probe_and_save(host_row.id)

            target_plat = snapshot.docker.oci_platform or snapshot.system.oci_platform
            remote_upload_dir = host_row.remote_image_upload_dir or settings.default_remote_image_upload_dir
            remote_cleanup = (
                host_row.remote_cleanup_image_archive
                if host_row.remote_cleanup_image_archive is not None
                else settings.remote_cleanup_image_archive
            )

            # 1. Ensure image on target host (with cross-arch fallback pipeline)
            img_policy = ImagePreparePolicy(
                target_platform=target_plat,
                images_cache_dir=self._paths.images_cache_dir,
                remote_upload_dir=remote_upload_dir,
                remote_cleanup_archive=remote_cleanup,
                local_cleanup_archive=settings.local_cleanup_image_archive,
                offline_mode=host_row.offline_mode,
            )
            await ensure_image_on_host(executor, spec.image, img_policy, self._build_puller(), ctx=ctx)

            # 2. Ensure model weights if missing
            host_model_dir = preflight["weight_path"]
            if not host_model_dir and auto_prepare_weights:
                model_roots = json.loads(host_row.model_root_dirs_json or "[]")
                host_model_dir = await ensure_model_weights_on_host(
                    executor,
                    spec.source,
                    model_root_dirs=model_roots,
                    local_models_cache_dir=self._paths.models_cache_dir,
                    downloader=self._build_downloader(),
                    preferred_hub=preferred_hub,
                    offline_mode=host_row.offline_mode,
                    ctx=ctx,
                )

            # 3. Render & execute docker run
            instance_id = f"inst-{uuid.uuid4().hex[:10]}"
            safe_model = spec.model_id.replace("/", "-").replace(".", "-")
            container_name = f"xpu-{safe_model}-{spec.profile_name}-{instance_id[-4:]}"
            docker_cmd = DockerCommandRenderer.build_shell_command(
                spec,
                instance_id=instance_id,
                container_name=container_name,
                host_model_dir=host_model_dir,
                host_snapshot=snapshot,
            )
            _APP_LOG.info("Launching container %s on %s: %s", container_name, host_row.name, docker_cmd)
            await ctx.report(stage="starting_container", progress_pct=92.0, message=f"Running {container_name}...")

            run_res = await executor.run(docker_cmd, timeout=120.0, use_docker_privilege=True)
            if not run_res.ok:
                raise RuntimeError(f"docker run failed: {run_res.stderr.strip() or run_res.stdout.strip()}")

            container_id = run_res.stdout.strip().splitlines()[-1].strip()
            async with self._db.session() as session:
                session.add(
                    ManagedContainer(
                        id=instance_id,
                        host_id=host_row.id,
                        container_id=container_id,
                        container_name=container_name,
                        model_id=spec.model_id,
                        platform_key=spec.platform_key,
                        profile_name=spec.profile_name,
                        engine=spec.engine,
                        image=spec.image,
                        device_ids_json=json.dumps(spec.device_ids),
                        host_port=spec.host_port,
                        container_port=spec.container_port,
                        docker_run_cmd=docker_cmd,
                        profile_snapshot_json=spec.model_dump_json(),
                        container_status="running",
                        service_status="loading",
                    )
                )

            await ctx.report(
                stage="launched",
                progress_pct=100.0,
                message=f"Container {container_name} started ({container_id[:12]})",
            )
            return {"instance_id": instance_id, "container_id": container_id, "container_name": container_name}

        return await self._tasks.submit(
            task_type="launch_container",
            title=f"Launch {model_id} ({profile_name}) on {host_row.name}",
            host_id=host_row.id,
            coro_fn=_run_launch,
        )

    async def list_instances(self, host_id: str | None = None, reconcile: bool = True) -> list[dict[str, Any]]:
        if reconcile:
            await self.reconcile_hosts(host_id=host_id)
        async with self._db.session() as session:
            stmt = select(ManagedContainer).order_by(ManagedContainer.created_at.desc())
            if host_id:
                stmt = stmt.where(ManagedContainer.host_id == host_id)
            rows = (await session.execute(stmt)).scalars().all()
            return [self._serialize(r) for r in rows]

    async def get_instance(self, instance_id: str) -> ManagedContainer:
        async with self._db.session() as session:
            row = await session.get(ManagedContainer, instance_id)
            if row:
                return row
            stmt = select(ManagedContainer).where(ManagedContainer.container_name == instance_id)
            row = (await session.execute(stmt)).scalar_one_or_none()
            if not row:
                raise KeyError(f"Instance not found: {instance_id}")
            return row

    async def reconcile_hosts(self, host_id: str | None = None) -> None:
        """Sync managed container statuses with live Docker daemon & recover containers via labels."""
        hosts = [await self._hosts.get_host(host_id)] if host_id else [
            await self._hosts.get_host(h["id"]) for h in await self._hosts.list_hosts()
        ]
        for host in hosts:
            try:
                executor = await self._hosts.get_executor(host.id)
                res = await executor.run(
                    "docker ps -a --no-trunc --filter label=xpu-pilot.managed=true --format '{{json .}}'",
                    timeout=15.0,
                    use_docker_privilege=True,
                )
                if not res.ok:
                    continue
                live_by_cid: dict[str, dict[str, Any]] = {}
                for line in res.stdout.splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        item = json.loads(line)
                        live_by_cid[str(item.get("ID") or "")] = item
                    except json.JSONDecodeError:
                        continue

                async with self._db.session() as session:
                    stmt = select(ManagedContainer).where(ManagedContainer.host_id == host.id)
                    db_rows = (await session.execute(stmt)).scalars().all()
                    known_cids = {r.container_id for r in db_rows}

                    for row in db_rows:
                        live = live_by_cid.get(row.container_id)
                        if not live:
                            if row.container_status != "removed":
                                row.container_status = "missing"
                                row.service_status = "error"
                            continue
                        raw_state = str(live.get("State") or live.get("Status") or "").lower()
                        is_running = "running" in raw_state or raw_state.startswith("up")
                        prev_status = row.container_status
                        row.container_status = "running" if is_running else "exited"
                        if not is_running:
                            if prev_status == "running" and not row.archived_log_path:
                                # Unexpected exit -> auto-archive container logs
                                row.archived_log_path = await self._archive_container_logs(
                                    executor, row.host_id, row.container_id, row.container_name
                                )
                            row.service_status = "stopped" if "exited (0)" in str(live.get("Status") or "").lower() else "error"

                    # Recover containers launched earlier with xpu-pilot labels
                    for cid, live in live_by_cid.items():
                        if cid in known_cids:
                            continue
                        labels_map = _parse_docker_labels(str(live.get("Labels") or ""))
                        inst_id = labels_map.get("xpu-pilot.instance_id") or f"inst-{cid[:10]}"
                        raw_state = str(live.get("State") or live.get("Status") or "").lower()
                        is_running = "running" in raw_state or raw_state.startswith("up")
                        session.add(
                            ManagedContainer(
                                id=inst_id,
                                host_id=host.id,
                                container_id=cid,
                                container_name=str(live.get("Names") or cid[:12]),
                                model_id=labels_map.get("xpu-pilot.model", "unknown"),
                                platform_key=labels_map.get("xpu-pilot.platform", "unknown"),
                                profile_name=labels_map.get("xpu-pilot.profile", "unknown"),
                                engine=labels_map.get("xpu-pilot.engine", "unknown"),
                                image=str(live.get("Image") or ""),
                                docker_run_cmd="# Recovered from Docker labels",
                                profile_snapshot_json="{}",
                                container_status="running" if is_running else "exited",
                                service_status="loading" if is_running else "stopped",
                            )
                        )
            except Exception as exc:
                _APP_LOG.debug("Reconcile skipped for %s: %s", host.id, exc)

    async def stop_container(self, instance_id: str) -> dict[str, Any]:
        row = await self.get_instance(instance_id)
        executor = await self._hosts.get_executor(row.host_id)
        res = await executor.run(f"docker stop {shlex.quote(row.container_id)}", timeout=60.0, use_docker_privilege=True)
        res.raise_for_error("Failed to stop container")
        _APP_LOG.info("Stopped container %s (%s)", row.container_name, row.id)
        async with self._db.session() as session:
            db_row = await session.get(ManagedContainer, row.id)
            if db_row:
                db_row.container_status = "exited"
                db_row.service_status = "stopped"
                return self._serialize(db_row)
        return self._serialize(row)

    async def start_container(self, instance_id: str) -> dict[str, Any]:
        row = await self.get_instance(instance_id)
        executor = await self._hosts.get_executor(row.host_id)
        res = await executor.run(f"docker start {shlex.quote(row.container_id)}", timeout=60.0, use_docker_privilege=True)
        res.raise_for_error("Failed to start container")
        _APP_LOG.info("Started container %s (%s)", row.container_name, row.id)
        async with self._db.session() as session:
            db_row = await session.get(ManagedContainer, row.id)
            if db_row:
                db_row.container_status = "running"
                db_row.service_status = "loading"
                return self._serialize(db_row)
        return self._serialize(row)

    async def restart_container(self, instance_id: str) -> dict[str, Any]:
        row = await self.get_instance(instance_id)
        executor = await self._hosts.get_executor(row.host_id)
        res = await executor.run(f"docker restart {shlex.quote(row.container_id)}", timeout=90.0, use_docker_privilege=True)
        res.raise_for_error("Failed to restart container")
        _APP_LOG.info("Restarted container %s (%s)", row.container_name, row.id)
        async with self._db.session() as session:
            db_row = await session.get(ManagedContainer, row.id)
            if db_row:
                db_row.container_status = "running"
                db_row.service_status = "loading"
                return self._serialize(db_row)
        return self._serialize(row)

    async def delete_container(self, instance_id: str) -> dict[str, Any]:
        """Archive container logs locally BEFORE removing the container from Docker."""
        row = await self.get_instance(instance_id)
        executor = await self._hosts.get_executor(row.host_id)
        archive_path = await self._archive_container_logs(
            executor, row.host_id, row.container_id, row.container_name
        )
        rm_res = await executor.run(f"docker rm -f {shlex.quote(row.container_id)}", timeout=60.0, use_docker_privilege=True)
        if not rm_res.ok and "no such container" not in rm_res.stderr.lower():
            rm_res.raise_for_error("Failed to delete container")
        _APP_LOG.info("Deleted container %s (%s); archived logs to %s", row.container_name, row.id, archive_path)
        async with self._db.session() as session:
            db_row = await session.get(ManagedContainer, row.id)
            if db_row:
                db_row.container_status = "removed"
                db_row.service_status = "removed"
                db_row.archived_log_path = archive_path
                return self._serialize(db_row)
        return self._serialize(row)

    async def _archive_container_logs(
        self,
        executor: Any,
        host_id: str,
        container_id: str,
        container_name: str,
    ) -> str:
        self._paths.container_logs_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
        safe_name = container_name.replace("/", "_")
        out_path = self._paths.container_logs_dir / f"{host_id}_{safe_name}_{ts}.log"
        res = await executor.run(
            f"docker logs --timestamps --tail 5000 {shlex.quote(container_id)}",
            timeout=30.0,
            use_docker_privilege=True,
        )
        content = res.stdout + ("\n--- STDERR ---\n" + res.stderr if res.stderr else "")
        out_path.write_text(content, encoding="utf-8")
        return str(out_path)

    async def export_container_logs(self, instance_id: str) -> Path:
        row = await self.get_instance(instance_id)
        if row.container_status == "removed" and row.archived_log_path and Path(row.archived_log_path).is_file():
            return Path(row.archived_log_path)
        executor = await self._hosts.get_executor(row.host_id)
        archived = await self._archive_container_logs(executor, row.host_id, row.container_id, row.container_name)
        async with self._db.session() as session:
            db_row = await session.get(ManagedContainer, row.id)
            if db_row:
                db_row.archived_log_path = archived
        return Path(archived)

    async def stream_logs(self, instance_id: str, tail: int = 200, follow: bool = True) -> AsyncIterator[str]:
        row = await self.get_instance(instance_id)
        if row.container_status == "removed" and row.archived_log_path and Path(row.archived_log_path).is_file():
            for line in Path(row.archived_log_path).read_text(encoding="utf-8", errors="replace").splitlines():
                yield line
            return
        executor = await self._hosts.get_executor(row.host_id)
        follow_flag = "-f " if follow else ""
        cmd = f"docker logs {follow_flag}--tail {int(tail)} {shlex.quote(row.container_id)}"
        async for line in executor.stream(cmd, use_docker_privilege=True):
            yield line

    @staticmethod
    def _serialize(row: ManagedContainer) -> dict[str, Any]:
        return {
            "id": row.id,
            "host_id": row.host_id,
            "container_id": row.container_id,
            "container_name": row.container_name,
            "model_id": row.model_id,
            "platform_key": row.platform_key,
            "profile_name": row.profile_name,
            "engine": row.engine,
            "image": row.image,
            "device_ids": json.loads(row.device_ids_json or "[]"),
            "host_port": row.host_port,
            "container_port": row.container_port,
            "docker_run_cmd": row.docker_run_cmd,
            "container_status": row.container_status,
            "service_status": row.service_status,
            "last_health_detail": row.last_health_detail,
            "archived_log_path": row.archived_log_path,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }


def _parse_docker_labels(raw: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for pair in raw.split(","):
        if "=" in pair:
            k, v = pair.split("=", 1)
            out[k.strip()] = v.strip()
    return out
