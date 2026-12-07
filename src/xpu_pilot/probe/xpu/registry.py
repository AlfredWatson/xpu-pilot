"""Registry of XPU hardware detectors for extensible accelerator probing."""

from __future__ import annotations

from xpu_pilot.executors.base import HostExecutor
from xpu_pilot.probe.schemas import XPUVendorSummary
from xpu_pilot.probe.xpu.ascend import AscendDetector
from xpu_pilot.probe.xpu.base import XPUDetector
from xpu_pilot.probe.xpu.nvidia import NvidiaDetector

_DETECTORS: list[XPUDetector] = [
    NvidiaDetector(),
    AscendDetector(),
]


def register_xpu_detector(detector: XPUDetector) -> None:
    """Register an additional XPU hardware detector (e.g. DCU, MLU)."""
    _DETECTORS.append(detector)


def list_xpu_detectors() -> list[XPUDetector]:
    return list(_DETECTORS)


async def detect_all_xpus(
    executor: HostExecutor,
    docker_runtimes: list[str],
) -> list[XPUVendorSummary]:
    """Run all registered XPU detectors and return summaries."""
    results: list[XPUVendorSummary] = []
    for detector in _DETECTORS:
        summary = await detector.detect(executor, docker_runtimes)
        results.append(summary)
    return results
