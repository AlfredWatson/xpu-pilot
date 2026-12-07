"""Background readiness poller checking /health and /v1/models on running containers."""

from __future__ import annotations

import asyncio
import json
import logging

import httpx
from sqlalchemy import select

from xpu_pilot.db.models import ManagedContainer
from xpu_pilot.db.session import Database
from xpu_pilot.services.host_service import HostService

_LOG = logging.getLogger("xpu_pilot.readiness")


class ReadinessPoller:
    """Periodically probes running model containers to distinguish 'loading' vs 'ready'."""

    def __init__(self, db: Database, host_service: HostService, interval_sec: float = 5.0) -> None:
        self._db = db
        self._hosts = host_service
        self._interval = interval_sec
        self._task: asyncio.Task[None] | None = None
        self._stop_ev = asyncio.Event()

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._stop_ev.clear()
            self._task = asyncio.create_task(self._loop(), name="readiness-poller")

    async def stop(self) -> None:
        self._stop_ev.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _loop(self) -> None:
        while not self._stop_ev.is_set():
            try:
                await self.poll_once()
            except Exception as exc:
                _LOG.debug("Readiness poll iteration error: %s", exc)
            try:
                await asyncio.wait_for(self._stop_ev.wait(), timeout=self._interval)
            except TimeoutError:
                pass

    async def poll_once(self) -> None:
        async with self._db.session() as session:
            stmt = select(ManagedContainer).where(ManagedContainer.container_status == "running")
            running = (await session.execute(stmt)).scalars().all()

        for row in running:
            if not row.host_port:
                continue
            snap = json.loads(row.profile_snapshot_json or "{}")
            health_path = snap.get("health_path", "/health")
            models_path = snap.get("models_path", "/v1/models")

            ready, detail = await self._probe_instance(row.host_id, row.host_port, health_path, models_path)
            new_status = "ready" if ready else "loading"
            async with self._db.session() as session:
                db_row = await session.get(ManagedContainer, row.id)
                if db_row and db_row.container_status == "running":
                    db_row.service_status = new_status
                    db_row.last_health_detail = detail

    async def _probe_instance(
        self,
        host_id: str,
        port: int,
        health_path: str,
        models_path: str,
    ) -> tuple[bool, str]:
        if host_id == "local":
            async with httpx.AsyncClient(timeout=3.0) as client:
                try:
                    r_models = await client.get(f"http://127.0.0.1:{port}{models_path}")
                    if r_models.status_code == 200:
                        return True, "v1/models 200 OK"
                except Exception:
                    pass
                try:
                    r_health = await client.get(f"http://127.0.0.1:{port}{health_path}")
                    if r_health.status_code == 200:
                        return True, "health 200 OK"
                    return False, f"health HTTP {r_health.status_code}"
                except Exception as exc:
                    return False, str(exc)

        executor = await self._hosts.get_executor(host_id)
        cmd = (
            f"python3 -c \"import urllib.request; "
            f"r=urllib.request.urlopen('http://127.0.0.1:{int(port)}{models_path}', timeout=2); "
            f"print(r.status)\""
        )
        res = await executor.run(cmd, timeout=5.0)
        if res.ok and "200" in res.stdout:
            return True, "v1/models 200 OK"
        return False, (res.stderr.strip() or "Model still loading")
