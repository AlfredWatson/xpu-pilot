"""Local host executor using asyncio subprocesses."""

from __future__ import annotations

import asyncio
import shutil
from collections.abc import AsyncIterator
from pathlib import Path

from xpu_pilot.executors.base import CancelledTransferError, CmdResult, ProgressCallback


class LocalExecutor:
    """Executes commands and file operations directly on the local machine."""

    def __init__(self, host_id: str = "local", use_sudo_docker: bool = False) -> None:
        self.host_id = host_id
        self.is_local = True
        self._use_sudo_docker = use_sudo_docker

    def _prepare_cmd(self, cmd: str, use_docker_privilege: bool) -> str:
        if use_docker_privilege and self._use_sudo_docker and not cmd.lstrip().startswith("sudo "):
            return f"sudo -n {cmd}"
        return cmd

    async def run(
        self,
        cmd: str,
        *,
        timeout: float | None = 30.0,
        use_docker_privilege: bool = False,
    ) -> CmdResult:
        prepared = self._prepare_cmd(cmd, use_docker_privilege)
        proc = await asyncio.create_subprocess_shell(
            prepared,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            return CmdResult(exit_code=124, stdout="", stderr=f"Command timed out after {timeout}s")

        return CmdResult(
            exit_code=proc.returncode or 0,
            stdout=stdout_b.decode("utf-8", errors="replace"),
            stderr=stderr_b.decode("utf-8", errors="replace"),
        )

    async def stream(
        self,
        cmd: str,
        *,
        use_docker_privilege: bool = False,
    ) -> AsyncIterator[str]:
        prepared = self._prepare_cmd(cmd, use_docker_privilege)
        proc = await asyncio.create_subprocess_shell(
            prepared,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        assert proc.stdout is not None
        try:
            while True:
                line = await proc.stdout.readline()
                if not line:
                    break
                yield line.decode("utf-8", errors="replace").rstrip("\r\n")
        finally:
            if proc.returncode is None:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=2.0)
                except TimeoutError:
                    proc.kill()
                    await proc.wait()

    async def disk_free_bytes(self, target_dir: str) -> int:
        path = Path(target_dir).expanduser()
        probe = path
        while not probe.exists() and probe.parent != probe:
            probe = probe.parent
        usage = shutil.disk_usage(probe)
        return usage.free

    async def upload_file_resumable(
        self,
        local_path: Path,
        remote_path: str,
        progress_cb: ProgressCallback | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> None:
        dest = Path(remote_path).expanduser()
        dest.parent.mkdir(parents=True, exist_ok=True)
        total = local_path.stat().st_size
        if dest.resolve() == local_path.resolve():
            if progress_cb:
                progress_cb(total, total, 0.0)
            return
        if cancel_event and cancel_event.is_set():
            raise CancelledTransferError("Transfer cancelled")
        await asyncio.to_thread(shutil.copy2, local_path, dest)
        if progress_cb:
            progress_cb(total, total, 0.0)

    async def sync_dir_resumable(
        self,
        local_dir: Path,
        remote_dir: str,
        progress_cb: ProgressCallback | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> None:
        dest_root = Path(remote_dir).expanduser()
        files = [p for p in local_dir.rglob("*") if p.is_file()]
        total_bytes = sum(p.stat().st_size for p in files)
        transferred = 0
        for src in files:
            if cancel_event and cancel_event.is_set():
                raise CancelledTransferError("Directory sync cancelled")
            rel = src.relative_to(local_dir)
            dst = dest_root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            size = src.stat().st_size
            if not (dst.exists() and dst.stat().st_size == size):
                await asyncio.to_thread(shutil.copy2, src, dst)
            transferred += size
            if progress_cb:
                progress_cb(transferred, total_bytes, 0.0)
        if not files and progress_cb:
            progress_cb(0, 0, 0.0)

    async def close(self) -> None:
        return None
