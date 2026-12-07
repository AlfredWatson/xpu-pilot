"""Base protocol for XPU hardware detectors."""

from __future__ import annotations

from typing import Protocol

from xpu_pilot.executors.base import HostExecutor
from xpu_pilot.probe.schemas import XPUVendorSummary


class XPUDetector(Protocol):
    """Interface for vendor-specific accelerator probing."""

    vendor: str

    async def detect(
        self,
        executor: HostExecutor,
        docker_runtimes: list[str],
    ) -> XPUVendorSummary:
        """Probe accelerator devices and container runtime readiness."""
        ...
