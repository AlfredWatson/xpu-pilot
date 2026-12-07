"""Host registry, executor management, SSH import, probing, and image engine tagging."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from xpu_pilot.configs.global_settings import GlobalSettingsManager
from xpu_pilot.core.crypto import SecretBox
from xpu_pilot.core.logging import get_redactor
from xpu_pilot.db.models import HostRecord, ImageEngineTag
from xpu_pilot.db.session import Database
from xpu_pilot.executors.base import HostExecutor
from xpu_pilot.executors.local import LocalExecutor
from xpu_pilot.executors.ssh import SSHConnectionConfig, SSHExecutor
from xpu_pilot.probe.docker_prober import probe_host
from xpu_pilot.probe.schemas import HostProbeSnapshot
from xpu_pilot.ssh.config_parser import SSHConfigHostCandidate, parse_ssh_config


class HostService:
    """Manages local and SSH hosts, executes probes, and persists snapshots."""

    def __init__(
        self,
        db: Database,
        secret_box: SecretBox,
        settings_mgr: GlobalSettingsManager,
    ) -> None:
        self._db = db
        self._secret_box = secret_box
        self._settings_mgr = settings_mgr
        self._executors: dict[str, HostExecutor] = {}

    async def ensure_local_host(self) -> HostRecord:
        settings = self._settings_mgr.load()
        async with self._db.session() as session:
            existing = await session.get(HostRecord, "local")
            if existing:
                return existing
            rec = HostRecord(
                id="local",
                name="local",
                is_local=True,
                source="local",
                model_root_dirs_json=json.dumps(settings.default_model_root_dirs),
            )
            session.add(rec)
            return rec

    async def list_hosts(self) -> list[dict[str, Any]]:
        await self.ensure_local_host()
        async with self._db.session() as session:
            rows = (await session.execute(select(HostRecord).order_by(HostRecord.is_local.desc(), HostRecord.name))).scalars().all()
            return [self._serialize_host(r) for r in rows]

    async def get_host(self, host_id_or_name: str) -> HostRecord:
        await self.ensure_local_host()
        async with self._db.session() as session:
            row = await session.get(HostRecord, host_id_or_name)
            if row:
                return row
            stmt = select(HostRecord).where(HostRecord.name == host_id_or_name)
            row = (await session.execute(stmt)).scalar_one_or_none()
            if not row:
                raise KeyError(f"Host not found: {host_id_or_name}")
            return row

    async def get_executor(self, host_id_or_name: str) -> HostExecutor:
        row = await self.get_host(host_id_or_name)
        if row.id in self._executors:
            return self._executors[row.id]
        if row.is_local:
            ex: HostExecutor = LocalExecutor(host_id="local", use_sudo_docker=row.use_sudo_docker)
        else:
            pwd = self._secret_box.decrypt(row.ssh_password_encrypted)
            pp = self._secret_box.decrypt(row.ssh_passphrase_encrypted)
            redactor = get_redactor()
            redactor.register(pwd)
            redactor.register(pp)
            ex = SSHExecutor(
                SSHConnectionConfig(
                    host_id=row.id,
                    ssh_host=row.ssh_host or row.name,
                    ssh_port=row.ssh_port,
                    ssh_user=row.ssh_user,
                    identity_file=row.ssh_identity_file,
                    proxy_jump=row.ssh_proxy_jump,
                    password=pwd,
                    passphrase=pp,
                    use_sudo_docker=row.use_sudo_docker,
                )
            )
        self._executors[row.id] = ex
        return ex

    async def add_ssh_host(
        self,
        *,
        name: str,
        ssh_host: str,
        ssh_port: int = 22,
        ssh_user: str | None = None,
        ssh_identity_file: str | None = None,
        ssh_proxy_jump: str | None = None,
        ssh_password: str | None = None,
        ssh_passphrase: str | None = None,
        use_sudo_docker: bool = False,
        source: str = "manual",
        remote_image_upload_dir: str | None = None,
        remote_cleanup_image_archive: bool | None = None,
        model_root_dirs: list[str] | None = None,
        offline_mode: bool = False,
        auto_probe: bool = True,
    ) -> dict[str, Any]:
        settings = self._settings_mgr.load()
        host_id = f"ssh-{uuid.uuid4().hex[:8]}"
        redactor = get_redactor()
        redactor.register(ssh_password)
        redactor.register(ssh_passphrase)

        async with self._db.session() as session:
            existing = (await session.execute(select(HostRecord).where(HostRecord.name == name))).scalar_one_or_none()
            if existing:
                raise ValueError(f"Host name '{name}' already exists")
            rec = HostRecord(
                id=host_id,
                name=name,
                is_local=False,
                source=source,
                ssh_host=ssh_host,
                ssh_port=ssh_port,
                ssh_user=ssh_user,
                ssh_identity_file=ssh_identity_file,
                ssh_proxy_jump=ssh_proxy_jump,
                ssh_password_encrypted=self._secret_box.encrypt(ssh_password),
                ssh_passphrase_encrypted=self._secret_box.encrypt(ssh_passphrase),
                use_sudo_docker=use_sudo_docker,
                remote_image_upload_dir=remote_image_upload_dir,
                remote_cleanup_image_archive=remote_cleanup_image_archive,
                model_root_dirs_json=json.dumps(
                    model_root_dirs if model_root_dirs is not None else settings.default_model_root_dirs
                ),
                offline_mode=offline_mode,
            )
            session.add(rec)

        if auto_probe:
            try:
                await self.probe_and_save(host_id)
            except Exception as exc:
                async with self._db.session() as session:
                    r = await session.get(HostRecord, host_id)
                    if r:
                        r.last_error = str(exc)
        return self._serialize_host(await self.get_host(host_id))

    async def update_host_policy(
        self,
        host_id: str,
        *,
        remote_image_upload_dir: str | None = None,
        remote_cleanup_image_archive: bool | None = None,
        model_root_dirs: list[str] | None = None,
        offline_mode: bool | None = None,
        use_sudo_docker: bool | None = None,
    ) -> dict[str, Any]:
        async with self._db.session() as session:
            row = await session.get(HostRecord, host_id)
            if not row:
                raise KeyError(f"Host not found: {host_id}")
            if remote_image_upload_dir is not None:
                row.remote_image_upload_dir = remote_image_upload_dir or None
            if remote_cleanup_image_archive is not None:
                row.remote_cleanup_image_archive = remote_cleanup_image_archive
            if model_root_dirs is not None:
                row.model_root_dirs_json = json.dumps(model_root_dirs)
            if offline_mode is not None:
                row.offline_mode = offline_mode
            if use_sudo_docker is not None:
                row.use_sudo_docker = use_sudo_docker
        # Invalidate cached executor if sudo setting changed
        if host_id in self._executors:
            await self._executors[host_id].close()
            del self._executors[host_id]
        return self._serialize_host(await self.get_host(host_id))

    async def delete_host(self, host_id: str) -> None:
        if host_id == "local":
            raise ValueError("Cannot delete local host")
        if host_id in self._executors:
            await self._executors[host_id].close()
            del self._executors[host_id]
        async with self._db.session() as session:
            row = await session.get(HostRecord, host_id)
            if not row:
                raise KeyError(f"Host not found: {host_id}")
            await session.delete(row)

    def scan_ssh_config_candidates(self) -> list[SSHConfigHostCandidate]:
        return parse_ssh_config()

    async def import_from_ssh_config(self, aliases: list[str]) -> list[dict[str, Any]]:
        candidates = {c.alias: c for c in self.scan_ssh_config_candidates()}
        imported: list[dict[str, Any]] = []
        for alias in aliases:
            if alias not in candidates:
                raise KeyError(f"SSH alias '{alias}' not found in ~/.ssh/config")
            c = candidates[alias]
            imported.append(
                await self.add_ssh_host(
                    name=c.alias,
                    ssh_host=c.hostname,
                    ssh_port=c.port,
                    ssh_user=c.user,
                    ssh_identity_file=c.identity_file,
                    ssh_proxy_jump=c.proxy_jump,
                    source="ssh_config",
                    auto_probe=True,
                )
            )
        return imported

    async def set_image_engine_tag(self, host_id: str, image_ref: str, engine: str | None) -> None:
        async with self._db.session() as session:
            stmt = select(ImageEngineTag).where(
                ImageEngineTag.host_id == host_id,
                ImageEngineTag.image_ref == image_ref,
            )
            existing = (await session.execute(stmt)).scalar_one_or_none()
            if not engine:
                if existing:
                    await session.delete(existing)
            elif existing:
                existing.engine = engine
            else:
                session.add(ImageEngineTag(host_id=host_id, image_ref=image_ref, engine=engine))

    async def get_manual_image_tags(self, host_id: str) -> dict[str, str]:
        async with self._db.session() as session:
            stmt = select(ImageEngineTag).where(ImageEngineTag.host_id == host_id)
            rows = (await session.execute(stmt)).scalars().all()
            return {r.image_ref: r.engine for r in rows}

    async def probe_and_save(self, host_id_or_name: str) -> HostProbeSnapshot:
        row = await self.get_host(host_id_or_name)
        executor = await self.get_executor(row.id)
        settings = self._settings_mgr.load()
        manual_tags = await self.get_manual_image_tags(row.id)

        extra_dirs: list[str] = json.loads(row.model_root_dirs_json or "[]")
        if not row.is_local:
            upload_dir = row.remote_image_upload_dir or settings.default_remote_image_upload_dir
            extra_dirs = extra_dirs + [upload_dir]

        snapshot = await probe_host(
            executor,
            extra_check_dirs=extra_dirs,
            engine_rules=settings.engine_image_rules,
            manual_tags=manual_tags,
        )
        async with self._db.session() as session:
            db_row = await session.get(HostRecord, row.id)
            if db_row:
                db_row.probe_snapshot_json = snapshot.model_dump_json()
                db_row.last_probed_at = datetime.now(UTC)
                db_row.last_error = None
        return snapshot

    @staticmethod
    def _serialize_host(row: HostRecord) -> dict[str, Any]:
        return {
            "id": row.id,
            "name": row.name,
            "is_local": row.is_local,
            "source": row.source,
            "ssh_host": row.ssh_host,
            "ssh_port": row.ssh_port,
            "ssh_user": row.ssh_user,
            "ssh_identity_file": row.ssh_identity_file,
            "ssh_proxy_jump": row.ssh_proxy_jump,
            "has_password": bool(row.ssh_password_encrypted),
            "use_sudo_docker": row.use_sudo_docker,
            "remote_image_upload_dir": row.remote_image_upload_dir,
            "remote_cleanup_image_archive": row.remote_cleanup_image_archive,
            "model_root_dirs": json.loads(row.model_root_dirs_json or "[]"),
            "offline_mode": row.offline_mode,
            "probe_snapshot": json.loads(row.probe_snapshot_json) if row.probe_snapshot_json else None,
            "last_probed_at": row.last_probed_at.isoformat() if row.last_probed_at else None,
            "last_error": row.last_error,
        }

    async def close_all(self) -> None:
        for ex in self._executors.values():
            await ex.close()
        self._executors.clear()
