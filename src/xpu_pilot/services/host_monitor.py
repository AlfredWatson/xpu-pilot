"""Reference-counted, demand-driven 3-tier telemetry polling service for local and SSH hosts."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime
from typing import Any

from xpu_pilot.configs.global_settings import GlobalSettingsManager
from xpu_pilot.probe.schemas import ActiveTunnelSummary, HostTelemetrySnapshot
from xpu_pilot.probe.telemetry import (
    TelemetrySamplingState,
    collect_fast_telemetry,
    collect_medium_telemetry,
    collect_slow_telemetry,
    detect_runtime_os_family,
)
from xpu_pilot.services.host_service import HostService
from xpu_pilot.services.tunnel_manager import SSHTunnelManager

_LOG = logging.getLogger("xpu_pilot.host_monitor")

VALID_TIERS = ("fast", "medium", "slow")


def _utc_iso() -> str:
    return datetime.now(UTC).isoformat()


class _HostMonitorEntry:
    """Per-host state, cached snapshot, sampling baseline, and 3-tier asyncio tasks."""

    def __init__(self, host_id: str) -> None:
        self.host_id = host_id
        self.snapshot = HostTelemetrySnapshot(host_id=host_id)
        self.state = TelemetrySamplingState()
        self.subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self.tasks: dict[str, asyncio.Task[None]] = {}
        self.locks: dict[str, asyncio.Lock] = {t: asyncio.Lock() for t in VALID_TIERS}
        self.stop_ev = asyncio.Event()


class HostMonitorService:
    """Runs 3-tier telemetry polling strictly for hosts with >=1 active subscriber."""

    def __init__(
        self,
        host_service: HostService,
        settings_mgr: GlobalSettingsManager,
        tunnel_mgr: SSHTunnelManager,
    ) -> None:
        self._hosts = host_service
        self._settings_mgr = settings_mgr
        self._tunnels = tunnel_mgr
        self._entries: dict[str, _HostMonitorEntry] = {}
        self._registry_lock = asyncio.Lock()

    @property
    def active_host_ids(self) -> list[str]:
        return sorted(hid for hid, ent in self._entries.items() if ent.subscribers)

    def _get_intervals(self) -> dict[str, float]:
        s = self._settings_mgr.load()
        return {
            "fast": max(1.0, float(s.monitor_fast_interval_sec)),
            "medium": max(3.0, float(s.monitor_medium_interval_sec)),
            "slow": max(15.0, float(s.monitor_slow_interval_sec)),
        }

    async def set_subscriptions(
        self,
        queue: asyncio.Queue[dict[str, Any]],
        host_ids: list[str],
    ) -> None:
        """Sync the exact set of host_ids subscribed by a WebSocket client queue."""
        desired = {h for h in host_ids if h}
        newly_added: list[str] = []
        existing_to_replay: list[str] = []

        async with self._registry_lock:
            # Remove queue from any host no longer in desired
            for hid, entry in list(self._entries.items()):
                if hid not in desired and queue in entry.subscribers:
                    entry.subscribers.discard(queue)
                    if not entry.subscribers:
                        await self._stop_entry_locked(hid)

            # Add queue to newly desired hosts
            for hid in desired:
                entry = self._entries.get(hid)
                if entry is None:
                    entry = _HostMonitorEntry(hid)
                    self._entries[hid] = entry
                    entry.subscribers.add(queue)
                    self._start_entry_tasks(entry)
                    newly_added.append(hid)
                else:
                    was_empty = len(entry.subscribers) == 0
                    entry.subscribers.add(queue)
                    if was_empty:
                        entry.stop_ev.clear()
                        self._start_entry_tasks(entry)
                        newly_added.append(hid)
                    else:
                        existing_to_replay.append(hid)

        # Replay cached snapshot immediately for already-monitored hosts
        for hid in existing_to_replay:
            entry = self._entries.get(hid)
            if entry is not None:
                self._push_to_queue(queue, hid, "snapshot", entry.snapshot)

    async def unsubscribe_all(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        """Detach a WebSocket client queue from all hosts and cancel idle pollers."""
        async with self._registry_lock:
            for hid in list(self._entries.keys()):
                entry = self._entries[hid]
                if queue in entry.subscribers:
                    entry.subscribers.discard(queue)
                    if not entry.subscribers:
                        await self._stop_entry_locked(hid)

    async def refresh_tiers(self, host_id: str, tiers: list[str] | None = None) -> HostTelemetrySnapshot:
        """Manually trigger immediate collection for selected tiers on a host."""
        target_tiers = [t for t in (tiers or list(VALID_TIERS)) if t in VALID_TIERS]
        entry = self._entries.get(host_id)
        if entry is None:
            return await self.collect_once(host_id, target_tiers)

        await asyncio.gather(*(self._run_tier(entry, t) for t in target_tiers))
        return entry.snapshot

    async def collect_once(
        self,
        host_id: str,
        tiers: list[str] | None = None,
    ) -> HostTelemetrySnapshot:
        """One-shot telemetry collection without starting background loops."""
        target_tiers = [t for t in (tiers or list(VALID_TIERS)) if t in VALID_TIERS]
        entry = self._entries.get(host_id) or _HostMonitorEntry(host_id)
        await asyncio.gather(*(self._run_tier(entry, t) for t in target_tiers))
        return entry.snapshot

    async def stop_all(self) -> None:
        """Cancel all active monitor tasks on application shutdown."""
        async with self._registry_lock:
            for hid in list(self._entries.keys()):
                await self._stop_entry_locked(hid)

    def _start_entry_tasks(self, entry: _HostMonitorEntry) -> None:
        entry.stop_ev.clear()
        for tier in VALID_TIERS:
            existing = entry.tasks.get(tier)
            if existing is None or existing.done():
                entry.tasks[tier] = asyncio.create_task(
                    self._tier_loop(entry, tier),
                    name=f"host-mon-{entry.host_id}-{tier}",
                )

    async def _stop_entry_locked(self, host_id: str) -> None:
        entry = self._entries.pop(host_id, None)
        if entry is None:
            return
        entry.stop_ev.set()
        for task in entry.tasks.values():
            task.cancel()
        for task in entry.tasks.values():
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception:
                pass
        entry.tasks.clear()

    async def _tier_loop(self, entry: _HostMonitorEntry, tier: str) -> None:
        while not entry.stop_ev.is_set():
            await self._run_tier(entry, tier)
            interval = self._get_intervals()[tier]
            try:
                await asyncio.wait_for(entry.stop_ev.wait(), timeout=interval)
            except TimeoutError:
                pass

    async def _run_tier(self, entry: _HostMonitorEntry, tier: str) -> None:
        lock = entry.locks[tier]
        if lock.locked():
            # Single-flight guard: skip overlapping execution if previous SSH probe is still running
            return
        async with lock:
            try:
                host_row = await self._hosts.get_host(entry.host_id)
                executor = await self._hosts.get_executor(host_row.id)
                snap_meta = json.loads(host_row.probe_snapshot_json) if host_row.probe_snapshot_json else {}
                os_family = detect_runtime_os_family(snap_meta.get("system", {}).get("os_family"))
                docker_runtimes: list[str] = snap_meta.get("docker", {}).get("runtimes", [])
                entry.snapshot.os_family = os_family

                if tier == "fast":
                    fast_res = await collect_fast_telemetry(executor, docker_runtimes=docker_runtimes)
                    entry.snapshot.xpu_summaries = fast_res.xpu_summaries
                    entry.snapshot.xpu_processes = fast_res.xpu_processes
                    entry.snapshot.fast_updated_at = _utc_iso()
                    entry.snapshot.errors.pop("fast", None)
                elif tier == "medium":
                    tunnels = [
                        ActiveTunnelSummary(
                            tunnel_id=t["tunnel_id"],
                            instance_id=t["instance_id"],
                            local_port=t["local_port"],
                            remote_port=t["remote_port"],
                        )
                        for t in self._tunnels.list_tunnels()
                        if t.get("host_id") == host_row.id
                    ]
                    med_res = await collect_medium_telemetry(
                        executor,
                        os_family=os_family,
                        state=entry.state,
                        ssh_host=host_row.ssh_host or "",
                        ssh_port=host_row.ssh_port,
                        ssh_user=host_row.ssh_user or "",
                        proxy_jump=host_row.ssh_proxy_jump or "",
                        active_tunnels=tunnels,
                    )
                    entry.snapshot.host_resources = med_res.host_resources
                    entry.snapshot.ssh = med_res.ssh
                    entry.snapshot.medium_updated_at = _utc_iso()
                    entry.snapshot.errors.pop("medium", None)
                elif tier == "slow":
                    settings = self._settings_mgr.load()
                    model_dirs: list[str] = json.loads(host_row.model_root_dirs_json or "[]")
                    role_paths: dict[str, list[str]] = {"系统根分区": ["/"]}
                    if model_dirs:
                        role_paths["模型目录"] = model_dirs
                    if not host_row.is_local:
                        upload_dir = host_row.remote_image_upload_dir or settings.default_remote_image_upload_dir
                        role_paths["镜像上传目录"] = [upload_dir]

                    slow_res = await collect_slow_telemetry(
                        executor,
                        os_family=os_family,
                        role_paths=role_paths,
                    )
                    entry.snapshot.storage_mounts = slow_res.storage_mounts
                    entry.snapshot.slow_updated_at = _utc_iso()
                    entry.snapshot.errors.pop("slow", None)
            except Exception as exc:
                _LOG.debug("Host monitor %s [%s] error: %s", entry.host_id, tier, exc)
                entry.snapshot.errors[tier] = str(exc)
                if tier == "medium":
                    entry.snapshot.ssh.connected = False
                    entry.snapshot.ssh.error = str(exc)

            self._broadcast(entry, tier)

    def _broadcast(self, entry: _HostMonitorEntry, tier: str) -> None:
        for q in list(entry.subscribers):
            self._push_to_queue(q, entry.host_id, tier, entry.snapshot)

    @staticmethod
    def _push_to_queue(
        queue: asyncio.Queue[dict[str, Any]],
        host_id: str,
        tier: str,
        snapshot: HostTelemetrySnapshot,
    ) -> None:
        payload = {
            "type": "telemetry",
            "host_id": host_id,
            "tier": tier,
            "snapshot": snapshot.model_dump(mode="json"),
        }
        try:
            queue.put_nowait(payload)
        except asyncio.QueueFull:
            pass
