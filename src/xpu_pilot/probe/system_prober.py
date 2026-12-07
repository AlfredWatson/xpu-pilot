"""System, OS (including Kylin), CPU architecture, memory, and disk probing."""

from __future__ import annotations

import platform
import shlex
import shutil

from xpu_pilot.executors.base import HostExecutor
from xpu_pilot.probe.schemas import DiskPartitionInfo, SystemInfo


def normalize_oci_arch(raw_arch: str) -> str:
    val = raw_arch.strip().lower()
    if val in ("x86_64", "amd64", "x64"):
        return "amd64"
    if val in ("aarch64", "arm64", "armv8l"):
        return "arm64"
    if val in ("ppc64le", "s390x", "loongarch64", "riscv64"):
        return val
    return val or "amd64"


def _parse_kv_file(text: str) -> dict[str, str]:
    data: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        data[k.strip()] = v.strip().strip('"').strip("'")
    return data


async def probe_system(
    executor: HostExecutor,
    extra_check_dirs: list[str] | None = None,
) -> SystemInfo:
    """Probe OS distribution (Linux/Kylin/macOS/Windows), architecture, CPU, memory, and disk."""
    if executor.is_local and platform.system() == "Windows":
        return await _probe_local_windows(extra_check_dirs or [])

    uname_res = await executor.run("uname -s && uname -m && uname -r")
    lines = [ln.strip() for ln in uname_res.stdout.splitlines() if ln.strip()]
    uname_s = lines[0] if len(lines) > 0 else "Linux"
    uname_m = lines[1] if len(lines) > 1 else "x86_64"
    kernel = lines[2] if len(lines) > 2 else ""

    if uname_s.lower() == "darwin":
        return await _probe_darwin(executor, uname_m, kernel, extra_check_dirs or [])

    return await _probe_linux_or_kylin(executor, uname_m, kernel, extra_check_dirs or [])


async def _probe_darwin(
    executor: HostExecutor,
    uname_m: str,
    kernel: str,
    extra_dirs: list[str],
) -> SystemInfo:
    sw = await executor.run("sw_vers -productName && sw_vers -productVersion")
    sw_lines = [ln.strip() for ln in sw.stdout.splitlines() if ln.strip()]
    distro_name = sw_lines[0] if len(sw_lines) > 0 else "macOS"
    distro_version = sw_lines[1] if len(sw_lines) > 1 else ""

    sys_res = await executor.run("sysctl -n hw.ncpu hw.memsize")
    sys_lines = [ln.strip() for ln in sys_res.stdout.splitlines() if ln.strip()]
    cpu_cores = int(sys_lines[0]) if len(sys_lines) > 0 and sys_lines[0].isdigit() else 0
    mem_total = int(sys_lines[1]) if len(sys_lines) > 1 and sys_lines[1].isdigit() else 0

    disks: list[DiskPartitionInfo] = []
    for target in (["/"] + extra_dirs):
        try:
            free_b = await executor.disk_free_bytes(target)
            usage = shutil.disk_usage("/") if target == "/" else shutil.disk_usage(".")
            disks.append(DiskPartitionInfo(mount_point=target, total_bytes=usage.total, free_bytes=free_b))
        except Exception:
            pass

    arch = normalize_oci_arch(uname_m)
    return SystemInfo(
        os_family="macos",
        distro_name=distro_name,
        distro_version=distro_version,
        kernel=kernel,
        arch=uname_m,
        oci_platform=f"linux/{arch}",
        cpu_cores=cpu_cores,
        memory_total_bytes=mem_total,
        memory_available_bytes=0,
        disks=disks,
        notes=[
            "macOS Docker runs inside a Linux VM and does not support Apple Metal GPU passthrough; "
            "suitable for CPU containers or controlling remote GPU/NPU servers."
        ],
    )


async def _probe_linux_or_kylin(
    executor: HostExecutor,
    uname_m: str,
    kernel: str,
    extra_dirs: list[str],
) -> SystemInfo:
    os_res = await executor.run(
        "cat /etc/os-release 2>/dev/null; echo '---KYINFO---'; "
        "cat /etc/.kyinfo 2>/dev/null; echo '---KYLIN_REL---'; "
        "cat /etc/kylin-release 2>/dev/null"
    )
    parts = os_res.stdout.split("---KYINFO---")
    os_rel_txt = parts[0] if len(parts) > 0 else ""
    rest = parts[1] if len(parts) > 1 else ""
    ky_parts = rest.split("---KYLIN_REL---")
    kyinfo_txt = ky_parts[0] if len(ky_parts) > 0 else ""
    kylin_rel_txt = ky_parts[1].strip() if len(ky_parts) > 1 else ""

    os_kv = _parse_kv_file(os_rel_txt)
    ky_kv = _parse_kv_file(kyinfo_txt)

    pretty = os_kv.get("PRETTY_NAME") or os_kv.get("NAME") or "Linux"
    version = os_kv.get("VERSION_ID") or os_kv.get("VERSION") or ""
    os_id = os_kv.get("ID", "").lower()

    is_kylin = (
        "kylin" in os_id
        or "kylin" in pretty.lower()
        or bool(ky_kv)
        or bool(kylin_rel_txt)
    )
    os_family = "kylin" if is_kylin else "linux"
    if is_kylin:
        distro_name = ky_kv.get("name") or kylin_rel_txt or pretty
        distro_version = ky_kv.get("milestone") or ky_kv.get("release") or version
    else:
        distro_name = pretty
        distro_version = version

    hw_res = await executor.run(
        "nproc 2>/dev/null || grep -c ^processor /proc/cpuinfo; "
        "awk '/MemTotal:/{t=$2} /MemAvailable:/{a=$2} END{print t*1024, a*1024}' /proc/meminfo"
    )
    hw_lines = [ln.strip() for ln in hw_res.stdout.splitlines() if ln.strip()]
    cpu_cores = int(hw_lines[0]) if len(hw_lines) > 0 and hw_lines[0].isdigit() else 0
    mem_total = 0
    mem_avail = 0
    if len(hw_lines) > 1:
        mem_parts = hw_lines[1].split()
        if len(mem_parts) >= 2:
            mem_total = int(mem_parts[0]) if mem_parts[0].isdigit() else 0
            mem_avail = int(mem_parts[1]) if mem_parts[1].isdigit() else 0

    disks: list[DiskPartitionInfo] = []
    seen_targets: set[str] = set()
    for target in ["/"] + extra_dirs:
        if target in seen_targets:
            continue
        seen_targets.add(target)
        q = shlex.quote(target)
        df_res = await executor.run(
            f"p={q}; while [ ! -e \"$p\" ] && [ \"$p\" != \"/\" ]; do p=$(dirname \"$p\"); done; "
            f"df -k -P \"$p\" | tail -n 1 | awk '{{print $2, $4}}'"
        )
        if df_res.ok and df_res.stdout.strip():
            cols = df_res.stdout.strip().splitlines()[-1].split()
            if len(cols) >= 2 and cols[0].isdigit() and cols[1].isdigit():
                disks.append(
                    DiskPartitionInfo(
                        mount_point=target,
                        total_bytes=int(cols[0]) * 1024,
                        free_bytes=int(cols[1]) * 1024,
                    )
                )

    arch = normalize_oci_arch(uname_m)
    return SystemInfo(
        os_family=os_family,
        distro_name=distro_name,
        distro_version=distro_version,
        kernel=kernel,
        arch=uname_m,
        oci_platform=f"linux/{arch}",
        cpu_cores=cpu_cores,
        memory_total_bytes=mem_total,
        memory_available_bytes=mem_avail,
        disks=disks,
    )


async def _probe_local_windows(extra_dirs: list[str]) -> SystemInfo:
    import os

    uname_m = platform.machine() or "AMD64"
    arch = normalize_oci_arch(uname_m)
    disks: list[DiskPartitionInfo] = []
    for target in ["C:\\"] + extra_dirs:
        try:
            usage = shutil.disk_usage(target)
            disks.append(DiskPartitionInfo(mount_point=target, total_bytes=usage.total, free_bytes=usage.free))
        except Exception:
            pass
    return SystemInfo(
        os_family="windows",
        distro_name=f"Windows {platform.release()}",
        distro_version=platform.version(),
        kernel=platform.version(),
        arch=uname_m,
        oci_platform=f"linux/{arch}",
        cpu_cores=os.cpu_count() or 0,
        disks=disks,
        notes=["Windows Docker Desktop uses WSL2 Linux containers."],
    )
