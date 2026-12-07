"""Huawei Ascend NPU hardware & ascend-docker-runtime detector."""

from __future__ import annotations

import re

from xpu_pilot.executors.base import HostExecutor
from xpu_pilot.probe.schemas import XPUDeviceInfo, XPUVendorSummary

_VER_RE = re.compile(r"Version:\s*([^\s|]+)")
_MEM_PAIR_RE = re.compile(r"(\d+)\s*/\s*(\d+)")
# Matches npu-smi info table rows such as:
# | 0     910B3               | OK            | 35.1   ... |
_NPU_HEADER_ROW_RE = re.compile(r"^\|\s*(\d+)\s+([A-Za-z0-9_\-]+)\s*\|")
# Matches chip info row such as:
# | 0     0                   | 0000:C1:00.0  | 0          | 1234 / 65536 |
_CHIP_ROW_RE = re.compile(r"^\|\s*(\d+)\s+\d+\s*\|\s*[0-9a-fA-F:.]+\s*\|(.*)$")


class AscendDetector:
    """Detects Huawei Ascend NPUs via npu-smi info, /dev/davinci*, and ascend runtime."""

    vendor = "ascend"

    async def detect(
        self,
        executor: HostExecutor,
        docker_runtimes: list[str],
    ) -> XPUVendorSummary:
        res = await executor.run(
            "npu-smi info 2>/dev/null; echo '---DEV---'; "
            "ls -1 /dev/davinci[0-9]* 2>/dev/null; echo '---DRV---'; "
            "test -d /usr/local/Ascend/driver && echo 'DRIVER_OK'"
        )
        runtime_ready = any("ascend" in r.lower() for r in docker_runtimes)
        parts = res.stdout.split("---DEV---")
        npu_txt = parts[0] if len(parts) > 0 else ""
        rest = parts[1] if len(parts) > 1 else ""
        drv_parts = rest.split("---DRV---")
        dev_txt = drv_parts[0] if len(drv_parts) > 0 else ""
        drv_ok = "DRIVER_OK" in (drv_parts[1] if len(drv_parts) > 1 else "")

        dev_nodes = [ln.strip() for ln in dev_txt.splitlines() if ln.strip()]
        if not npu_txt.strip() and not dev_nodes:
            return XPUVendorSummary(
                vendor=self.vendor,
                available=False,
                runtime_ready=runtime_ready,
                runtime_name="ascend" if runtime_ready else "",
            )

        driver_ver = ""
        if m := _VER_RE.search(npu_txt):
            driver_ver = m.group(1)

        npu_names: dict[int, str] = {}
        npu_mem: dict[int, tuple[int, int]] = {}
        for raw_line in npu_txt.splitlines():
            line = raw_line.strip()
            if m_chip := _CHIP_ROW_RE.match(line):
                idx = int(m_chip.group(1))
                mem_col = m_chip.group(2)
                pairs = _MEM_PAIR_RE.findall(mem_col)
                if pairs:
                    # Prefer the largest total memory pair (HBM/DDR capacity)
                    best_used, best_total = max(
                        ((int(u), int(t)) for u, t in pairs),
                        key=lambda pair: pair[1],
                    )
                    npu_mem[idx] = (best_used, best_total)
            elif m_hdr := _NPU_HEADER_ROW_RE.match(line):
                idx = int(m_hdr.group(1))
                chip_name = m_hdr.group(2)
                if not chip_name.isdigit():
                    npu_names[idx] = f"Ascend {chip_name}"

        indices = sorted(set(npu_names.keys()) | {
            int(re.search(r"davinci(\d+)$", n).group(1))
            for n in dev_nodes
            if re.search(r"davinci(\d+)$", n)
        })

        devices: list[XPUDeviceInfo] = []
        for idx in indices:
            used_mb, total_mb = npu_mem.get(idx, (0, 0))
            devices.append(
                XPUDeviceInfo(
                    vendor=self.vendor,
                    index=idx,
                    name=npu_names.get(idx, f"Ascend NPU {idx}"),
                    memory_total_mb=total_mb,
                    memory_used_mb=used_mb,
                    driver_version=driver_ver,
                    extra={"device_node": f"/dev/davinci{idx}"},
                )
            )

        notes: list[str] = []
        if devices and not runtime_ready:
            notes.append(
                "Ascend NPUs detected without 'ascend' Docker runtime; "
                "xpu-pilot will fall back to explicit /dev/davinci* and driver mounts."
            )
        if devices and not drv_ok:
            notes.append("/usr/local/Ascend/driver was not found on host.")

        return XPUVendorSummary(
            vendor=self.vendor,
            available=bool(devices),
            driver_version=driver_ver,
            runtime_ready=runtime_ready,
            runtime_name="ascend" if runtime_ready else "",
            devices=devices,
            notes=notes,
        )
