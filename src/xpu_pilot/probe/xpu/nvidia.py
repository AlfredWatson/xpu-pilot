"""NVIDIA GPU hardware & nvidia-container-toolkit runtime detector."""

from __future__ import annotations

from xpu_pilot.executors.base import HostExecutor
from xpu_pilot.probe.schemas import XPUDeviceInfo, XPUVendorSummary


def _to_int(val: str) -> int:
    val = val.strip()
    try:
        return int(float(val))
    except ValueError:
        return 0


def _to_float(val: str) -> float | None:
    val = val.strip()
    try:
        return float(val)
    except ValueError:
        return None


class NvidiaDetector:
    """Detects NVIDIA GPUs via nvidia-smi and checks docker nvidia runtime."""

    vendor = "nvidia"

    async def detect(
        self,
        executor: HostExecutor,
        docker_runtimes: list[str],
    ) -> XPUVendorSummary:
        res = await executor.run(
            "nvidia-smi --query-gpu=index,name,memory.total,memory.used,utilization.gpu,"
            "driver_version,temperature.gpu,power.draw,power.limit,utilization.memory,fan.speed "
            "--format=csv,noheader,nounits"
        )
        runtime_ready = any("nvidia" in r.lower() for r in docker_runtimes)
        if not res.ok or not res.stdout.strip():
            return XPUVendorSummary(
                vendor=self.vendor,
                available=False,
                runtime_ready=runtime_ready,
                runtime_name="nvidia" if runtime_ready else "",
            )

        devices: list[XPUDeviceInfo] = []
        driver_ver = ""
        for line in res.stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            cols = [c.strip() for c in line.split(",")]
            if len(cols) < 6:
                continue
            driver_ver = cols[5]
            devices.append(
                XPUDeviceInfo(
                    vendor=self.vendor,
                    index=_to_int(cols[0]),
                    name=cols[1],
                    memory_total_mb=_to_int(cols[2]),
                    memory_used_mb=_to_int(cols[3]),
                    utilization_pct=_to_float(cols[4]),
                    driver_version=driver_ver,
                    temperature_c=_to_float(cols[6]) if len(cols) > 6 else None,
                    power_draw_w=_to_float(cols[7]) if len(cols) > 7 else None,
                    power_limit_w=_to_float(cols[8]) if len(cols) > 8 else None,
                    memory_utilization_pct=_to_float(cols[9]) if len(cols) > 9 else None,
                    fan_speed_pct=_to_float(cols[10]) if len(cols) > 10 else None,
                )
            )

        notes: list[str] = []
        if devices and not runtime_ready:
            notes.append("NVIDIA GPUs detected, but Docker 'nvidia' runtime was not found in docker info.")

        return XPUVendorSummary(
            vendor=self.vendor,
            available=bool(devices),
            driver_version=driver_ver,
            runtime_ready=runtime_ready,
            runtime_name="nvidia" if runtime_ready else "",
            devices=devices,
            notes=notes,
        )
