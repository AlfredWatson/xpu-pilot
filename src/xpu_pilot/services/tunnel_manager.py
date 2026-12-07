"""SSH local port forwarding manager for remote model inference containers."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

import asyncssh

from xpu_pilot.executors.ssh import SSHExecutor
from xpu_pilot.services.host_service import HostService


@dataclass
class ActiveTunnel:
    tunnel_id: str
    instance_id: str
    host_id: str
    local_port: int
    remote_port: int
    listener: asyncssh.SSHListener


class SSHTunnelManager:
    """Manages local 127.0.0.1:<local_port> -> remote:127.0.0.1:<remote_port> SSH tunnels."""

    def __init__(self, host_service: HostService) -> None:
        self._hosts = host_service
        self._tunnels: dict[str, ActiveTunnel] = {}

    async def open_tunnel(
        self,
        *,
        instance_id: str,
        host_id: str,
        remote_port: int,
        local_port: int = 0,
    ) -> dict[str, Any]:
        # Reuse existing tunnel for same instance if already open
        for t in self._tunnels.values():
            if t.instance_id == instance_id and t.remote_port == remote_port:
                return self._serialize(t)

        executor = await self._hosts.get_executor(host_id)
        if not isinstance(executor, SSHExecutor):
            raise ValueError("SSH tunnel is only applicable to remote SSH hosts")

        conn = await executor.get_connection()
        listener = await conn.forward_local_port("127.0.0.1", local_port, "127.0.0.1", remote_port)
        actual_local_port = listener.get_port()
        tunnel_id = f"tun-{uuid.uuid4().hex[:8]}"
        tun = ActiveTunnel(
            tunnel_id=tunnel_id,
            instance_id=instance_id,
            host_id=host_id,
            local_port=actual_local_port,
            remote_port=remote_port,
            listener=listener,
        )
        self._tunnels[tunnel_id] = tun
        return self._serialize(tun)

    def get_for_instance(self, instance_id: str) -> dict[str, Any] | None:
        for t in self._tunnels.values():
            if t.instance_id == instance_id:
                return self._serialize(t)
        return None

    def list_tunnels(self) -> list[dict[str, Any]]:
        return [self._serialize(t) for t in self._tunnels.values()]

    async def close_tunnel(self, tunnel_id: str) -> None:
        tun = self._tunnels.pop(tunnel_id, None)
        if tun:
            tun.listener.close()
            await tun.listener.wait_closed()

    async def close_all(self) -> None:
        for tid in list(self._tunnels.keys()):
            await self.close_tunnel(tid)

    @staticmethod
    def _serialize(t: ActiveTunnel) -> dict[str, Any]:
        return {
            "tunnel_id": t.tunnel_id,
            "instance_id": t.instance_id,
            "host_id": t.host_id,
            "local_port": t.local_port,
            "remote_port": t.remote_port,
            "local_url": f"http://127.0.0.1:{t.local_port}",
        }
