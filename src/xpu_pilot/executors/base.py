"""Unified HostExecutor protocol, command result, and transfer progress types."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class CmdResult:
    """Result of executing a shell command on a host."""

    exit_code: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.exit_code == 0

    def raise_for_error(self, context: str = "") -> None:
        if not self.ok:
            prefix = f"{context}: " if context else ""
            detail = self.stderr.strip() or self.stdout.strip() or f"exit code {self.exit_code}"
            raise RuntimeError(f"{prefix}{detail}")


ProgressCallback = Callable[[int, int, float], None]  # (transferred_bytes, total_bytes, speed_bps)


class CancelledTransferError(RuntimeError):
    """Raised when a file or directory transfer is cancelled by the user."""


class HostExecutor(Protocol):
    """Unified interface for running commands and transferring files on local or SSH hosts."""

    host_id: str
    is_local: bool

    async def run(
        self,
        cmd: str,
        *,
        timeout: float | None = 30.0,
        use_docker_privilege: bool = False,
    ) -> CmdResult:
        """Execute a command and return its complete stdout/stderr and exit code."""
        ...

    def stream(
        self,
        cmd: str,
        *,
        use_docker_privilege: bool = False,
    ) -> AsyncIterator[str]:
        """Stream stdout/stderr lines from a long-running command."""
        ...

    async def disk_free_bytes(self, target_dir: str) -> int:
        """Return available bytes on the filesystem containing target_dir."""
        ...

    async def upload_file_resumable(
        self,
        local_path: Path,
        remote_path: str,
        progress_cb: ProgressCallback | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> None:
        """Upload a local file to target path with resumable .part staging and atomic rename."""
        ...

    async def sync_dir_resumable(
        self,
        local_dir: Path,
        remote_dir: str,
        progress_cb: ProgressCallback | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> None:
        """Incrementally sync a local directory to target directory with resumable file transfers."""
        ...

    async def close(self) -> None:
        """Release any underlying connection resources."""
        ...
