"""Agentless remote SSH executor with ProxyJump support and resumable SFTP transfers."""

from __future__ import annotations

import asyncio
import posixpath
import shlex
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

import asyncssh

from xpu_pilot.executors.base import CancelledTransferError, CmdResult, ProgressCallback


@dataclass
class SSHConnectionConfig:
    """Resolved connection parameters for an SSH host."""

    host_id: str
    ssh_host: str
    ssh_port: int = 22
    ssh_user: str | None = None
    identity_file: str | None = None
    proxy_jump: str | None = None
    password: str | None = None
    passphrase: str | None = None
    use_sudo_docker: bool = False


class SSHExecutor:
    """Executes commands and resumable SFTP transfers on a remote host via asyncssh."""

    def __init__(self, config: SSHConnectionConfig) -> None:
        self.host_id = config.host_id
        self.is_local = False
        self._cfg = config
        self._conn: asyncssh.SSHClientConnection | None = None
        self._tunnel_conns: list[asyncssh.SSHClientConnection] = []
        self._lock = asyncio.Lock()

    def _prepare_cmd(self, cmd: str, use_docker_privilege: bool) -> str:
        if use_docker_privilege and self._cfg.use_sudo_docker and not cmd.lstrip().startswith("sudo "):
            return f"sudo -n {cmd}"
        return cmd

    async def _connect_hop(
        self,
        host: str,
        port: int,
        user: str | None,
        identity_file: str | None = None,
        password: str | None = None,
        passphrase: str | None = None,
        tunnel: asyncssh.SSHClientConnection | None = None,
    ) -> asyncssh.SSHClientConnection:
        kwargs: dict = {
            "host": host,
            "port": port,
            "known_hosts": None,
            "connect_timeout": 15,
        }
        if user:
            kwargs["username"] = user
        if identity_file:
            expanded = str(Path(identity_file).expanduser())
            if Path(expanded).is_file():
                kwargs["client_keys"] = [expanded]
        if passphrase:
            kwargs["passphrase"] = passphrase
        if password:
            kwargs["password"] = password
        if tunnel is not None:
            kwargs["tunnel"] = tunnel
        return await asyncssh.connect(**kwargs)

    async def get_connection(self) -> asyncssh.SSHClientConnection:
        async with self._lock:
            if self._conn is not None and not self._conn.is_closed():
                return self._conn

            tunnel: asyncssh.SSHClientConnection | None = None
            if self._cfg.proxy_jump:
                # Support comma-separated jump chain: user@jump1:22,jump2
                for hop in [h.strip() for h in self._cfg.proxy_jump.split(",") if h.strip()]:
                    hop_user: str | None = None
                    hop_host = hop
                    hop_port = 22
                    if "@" in hop_host:
                        hop_user, hop_host = hop_host.split("@", 1)
                    if ":" in hop_host:
                        hop_host, port_s = hop_host.rsplit(":", 1)
                        hop_port = int(port_s)
                    tunnel = await self._connect_hop(hop_host, hop_port, hop_user, tunnel=tunnel)
                    self._tunnel_conns.append(tunnel)

            self._conn = await self._connect_hop(
                host=self._cfg.ssh_host,
                port=self._cfg.ssh_port,
                user=self._cfg.ssh_user,
                identity_file=self._cfg.identity_file,
                password=self._cfg.password,
                passphrase=self._cfg.passphrase,
                tunnel=tunnel,
            )
            return self._conn

    async def run(
        self,
        cmd: str,
        *,
        timeout: float | None = 30.0,
        use_docker_privilege: bool = False,
    ) -> CmdResult:
        conn = await self.get_connection()
        prepared = self._prepare_cmd(cmd, use_docker_privilege)
        try:
            res = await asyncio.wait_for(conn.run(prepared, check=False), timeout=timeout)
        except TimeoutError:
            return CmdResult(exit_code=124, stdout="", stderr=f"SSH command timed out after {timeout}s")
        return CmdResult(
            exit_code=res.exit_status if res.exit_status is not None else -1,
            stdout=res.stdout if isinstance(res.stdout, str) else (res.stdout or b"").decode("utf-8", "replace"),
            stderr=res.stderr if isinstance(res.stderr, str) else (res.stderr or b"").decode("utf-8", "replace"),
        )

    async def stream(
        self,
        cmd: str,
        *,
        use_docker_privilege: bool = False,
    ) -> AsyncIterator[str]:
        conn = await self.get_connection()
        prepared = self._prepare_cmd(cmd, use_docker_privilege)
        async with conn.create_process(prepared, stderr=asyncssh.STDOUT) as proc:
            async for line in proc.stdout:
                yield line.rstrip("\r\n")

    async def disk_free_bytes(self, target_dir: str) -> int:
        # Ensure parent or target exists for df -k -P probing
        quoted = shlex.quote(target_dir)
        res = await self.run(
            f"p={quoted}; while [ ! -e \"$p\" ] && [ \"$p\" != \"/\" ]; do p=$(dirname \"$p\"); done; "
            f"df -k -P \"$p\" | tail -n 1 | awk '{{print $4}}'"
        )
        res.raise_for_error("Failed to check remote disk space")
        try:
            avail_kb = int(res.stdout.strip().splitlines()[-1])
        except (IndexError, ValueError) as exc:
            raise RuntimeError(f"Unexpected df output: {res.stdout!r}") from exc
        return avail_kb * 1024

    async def upload_file_resumable(
        self,
        local_path: Path,
        remote_path: str,
        progress_cb: ProgressCallback | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> None:
        conn = await self.get_connection()
        total_size = local_path.stat().st_size
        remote_dir = posixpath.dirname(remote_path) or "."
        part_path = f"{remote_path}.part"

        mkdir_res = await self.run(f"mkdir -p {shlex.quote(remote_dir)}")
        mkdir_res.raise_for_error("Failed to create remote directory")

        async with conn.start_sftp_client() as sftp:
            # Check if final file already exists with exact same size
            try:
                final_stat = await sftp.stat(remote_path)
                if final_stat.size == total_size:
                    if progress_cb:
                        progress_cb(total_size, total_size, 0.0)
                    return
            except asyncssh.SFTPNoSuchFile:
                pass

            offset = 0
            try:
                part_stat = await sftp.stat(part_path)
                if part_stat.size is not None and 0 < part_stat.size <= total_size:
                    offset = int(part_stat.size)
            except asyncssh.SFTPNoSuchFile:
                offset = 0

            chunk_size = 256 * 1024
            start_ts = time.monotonic()
            session_bytes = 0

            with local_path.open("rb") as local_fh:
                local_fh.seek(offset)
                mode = "r+b" if offset > 0 else "wb"
                async with sftp.open(part_path, mode) as remote_fh:
                    if offset > 0:
                        await remote_fh.seek(offset)
                    sent = offset
                    if progress_cb:
                        progress_cb(sent, total_size, 0.0)
                    while True:
                        if cancel_event and cancel_event.is_set():
                            raise CancelledTransferError("Remote SFTP upload cancelled")
                        chunk = local_fh.read(chunk_size)
                        if not chunk:
                            break
                        await remote_fh.write(chunk)
                        sent += len(chunk)
                        session_bytes += len(chunk)
                        elapsed = max(time.monotonic() - start_ts, 0.001)
                        if progress_cb:
                            progress_cb(sent, total_size, session_bytes / elapsed)

            final_part = await sftp.stat(part_path)
            if final_part.size != total_size:
                raise RuntimeError(
                    f"SFTP size mismatch after upload: expected {total_size}, got {final_part.size}"
                )
            try:
                await sftp.remove(remote_path)
            except asyncssh.SFTPNoSuchFile:
                pass
            await sftp.rename(part_path, remote_path)

    async def sync_dir_resumable(
        self,
        local_dir: Path,
        remote_dir: str,
        progress_cb: ProgressCallback | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> None:
        files = sorted([p for p in local_dir.rglob("*") if p.is_file()])
        total_bytes = sum(p.stat().st_size for p in files)
        completed_bytes = 0

        for src in files:
            if cancel_event and cancel_event.is_set():
                raise CancelledTransferError("Remote directory sync cancelled")
            rel = src.relative_to(local_dir).as_posix()
            dst = posixpath.join(remote_dir.rstrip("/"), rel)
            file_size = src.stat().st_size

            def _file_progress(sent: int, _f_total: int, speed: float, base: int = completed_bytes) -> None:
                if progress_cb:
                    progress_cb(base + sent, total_bytes, speed)

            await self.upload_file_resumable(
                local_path=src,
                remote_path=dst,
                progress_cb=_file_progress,
                cancel_event=cancel_event,
            )
            completed_bytes += file_size

        if not files and progress_cb:
            progress_cb(0, 0, 0.0)

    async def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None
        for t in reversed(self._tunnel_conns):
            t.close()
        self._tunnel_conns.clear()
