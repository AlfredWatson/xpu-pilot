"""Tiered telemetry collection for GPUs/NPUs, compute processes, host resources, storage, and SSH."""

from __future__ import annotations

import platform
import re
import shlex
import time
from dataclasses import dataclass

from xpu_pilot.executors.base import HostExecutor
from xpu_pilot.probe.schemas import (
    ActiveTunnelSummary,
    FastTelemetryPayload,
    HostResourceTelemetry,
    MediumTelemetryPayload,
    SlowTelemetryPayload,
    SSHConnectionTelemetry,
    SSHSessionInfo,
    StorageMountInfo,
    XPUProcessInfo,
)
from xpu_pilot.probe.xpu.registry import detect_all_xpus

_PSEUDO_FS_TYPES = frozenset(
    {
        "proc",
        "sysfs",
        "devtmpfs",
        "devpts",
        "tmpfs",
        "cgroup",
        "cgroup2",
        "pstore",
        "securityfs",
        "debugfs",
        "tracefs",
        "hugetlbfs",
        "mqueue",
        "fusectl",
        "configfs",
        "binfmt_misc",
        "autofs",
        "overlay",
        "squashfs",
        "nsfs",
        "rpc_pipefs",
        "efivarfs",
        "bpf",
        "fuse.gvfsd-fuse",
        "fuse.portal",
    }
)

_NETWORK_FS_TYPES = frozenset(
    {
        "nfs",
        "nfs4",
        "beegfs",
        "lustre",
        "ceph",
        "fuse.ceph",
        "cifs",
        "smbfs",
        "smb3",
        "glusterfs",
        "fuse.glusterfs",
        "juicefs",
        "fuse.juicefs",
        "gpfs",
        "fuse.sshfs",
        "9p",
    }
)

_VIRTUAL_NET_PREFIXES = ("lo", "veth", "docker", "br-", "virbr", "cni", "flannel", "cali", "tunl")
_MACOS_SKIP_MOUNTS = (
    "/dev",
    "/System/Volumes/VM",
    "/System/Volumes/Preboot",
    "/System/Volumes/Update",
    "/System/Volumes/xarts",
    "/System/Volumes/iSCPreboot",
    "/System/Volumes/Hardware",
)

_NPU_PROC_ROW_RE = re.compile(
    r"^\|\s*(\d+)\s+\d+\s*\|\s*(\d+)\s*\|\s*([^|]+?)\s*\|\s*(\d+)\s*\|$"
)
_CONTAINER_ID_RE = re.compile(r"(?:docker[-/]|containerd[-/]|cri-containerd[-/])([0-9a-f]{12,64})")


@dataclass
class TelemetrySamplingState:
    """Per-host previous counter values for delta-based CPU and network rate calculation."""

    prev_cpu_total: int | None = None
    prev_cpu_idle: int | None = None
    prev_net_rx: int | None = None
    prev_net_tx: int | None = None
    prev_net_ts: float | None = None


def _safe_int(val: str, default: int = 0) -> int:
    try:
        return int(float(val.strip()))
    except (ValueError, TypeError):
        return default


def _safe_float(val: str) -> float | None:
    try:
        return float(val.strip())
    except (ValueError, TypeError):
        return None


def _parse_proc_stat_line(line: str) -> tuple[int, int] | None:
    parts = line.strip().split()
    if len(parts) < 5 or parts[0] != "cpu":
        return None
    nums = [_safe_int(x) for x in parts[1:]]
    total = sum(nums)
    idle = nums[3] + (nums[4] if len(nums) > 4 else 0)
    return total, idle


def _is_network_mount(device: str, fstype: str) -> bool:
    ft = fstype.lower()
    if ft in _NETWORK_FS_TYPES:
        return True
    if device.startswith("//"):
        return True
    if ":" in device and not device.startswith("/dev/"):
        return True
    return False


def _match_role_tags(mount_point: str, role_paths: dict[str, list[str]]) -> list[str]:
    tags: list[str] = []
    norm_mnt = mount_point.rstrip("/") or "/"
    for role, paths in role_paths.items():
        for p in paths:
            if not p:
                continue
            norm_p = p.rstrip("/") or "/"
            if norm_p == norm_mnt:
                tags.append(role)
                break
    return tags


def _resolve_longest_mount(target_path: str, mounts: list[str]) -> str | None:
    norm_target = target_path.rstrip("/") or "/"
    best: str | None = None
    for mnt in mounts:
        norm_mnt = mnt.rstrip("/") or "/"
        if norm_mnt == "/" or norm_target == norm_mnt or norm_target.startswith(norm_mnt + "/"):
            if best is None or len(norm_mnt) > len(best):
                best = mnt
    return best


async def _enrich_processes(
    executor: HostExecutor,
    raw_procs: list[XPUProcessInfo],
) -> list[XPUProcessInfo]:
    if not raw_procs:
        return []
    pids = sorted({p.pid for p in raw_procs if p.pid > 0})
    if not pids:
        return raw_procs

    pid_csv = ",".join(str(p) for p in pids)
    pid_space = " ".join(str(p) for p in pids)
    cmd = (
        f"ps -ww -o pid=,user:64=,etimes=,etime=,args= -p {pid_csv} 2>/dev/null; "
        f"echo '---CGROUP---'; "
        f"for p in {pid_space}; do echo \"===PID:$p===\"; head -n 5 /proc/$p/cgroup 2>/dev/null; done"
    )
    res = await executor.run(cmd, timeout=10.0)
    if not res.ok:
        return raw_procs

    ps_section, _, cg_section = res.stdout.partition("---CGROUP---")
    ps_info: dict[int, tuple[str, int, str, str]] = {}
    for line in ps_section.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        parts = stripped.split(None, 4)
        if len(parts) < 4 or not parts[0].isdigit():
            continue
        pid = int(parts[0])
        user = parts[1]
        etimes = _safe_int(parts[2])
        etime = parts[3]
        command = parts[4] if len(parts) > 4 else ""
        ps_info[pid] = (user, etimes, etime, command)

    cg_hints: dict[int, str] = {}
    current_pid: int | None = None
    for line in cg_section.splitlines():
        s = line.strip()
        if s.startswith("===PID:") and s.endswith("==="):
            pid_s = s[7:-3]
            current_pid = int(pid_s) if pid_s.isdigit() else None
            continue
        if current_pid is not None and current_pid not in cg_hints:
            if m := _CONTAINER_ID_RE.search(s):
                cg_hints[current_pid] = m.group(1)[:12]

    enriched: list[XPUProcessInfo] = []
    for proc in raw_procs:
        info = ps_info.get(proc.pid)
        if info:
            user, etimes, etime, full_cmd = info
            enriched.append(
                proc.model_copy(
                    update={
                        "user": user or proc.user,
                        "elapsed_seconds": etimes,
                        "elapsed_str": etime,
                        "command": full_cmd or proc.command or proc.process_name,
                        "container_hint": cg_hints.get(proc.pid, ""),
                    }
                )
            )
        else:
            enriched.append(
                proc.model_copy(
                    update={
                        "command": proc.command or proc.process_name,
                        "container_hint": cg_hints.get(proc.pid, ""),
                    }
                )
            )
    return enriched


async def _collect_nvidia_processes(executor: HostExecutor) -> list[XPUProcessInfo]:
    res = await executor.run(
        "nvidia-smi --query-gpu=index,uuid --format=csv,noheader,nounits; "
        "echo '---APPS---'; "
        "nvidia-smi --query-compute-apps=gpu_uuid,pid,used_gpu_memory,process_name --format=csv,noheader,nounits",
        timeout=10.0,
    )
    if not res.ok:
        return []
    gpu_section, _, apps_section = res.stdout.partition("---APPS---")
    uuid_to_idx: dict[str, int] = {}
    for line in gpu_section.splitlines():
        cols = [c.strip() for c in line.split(",")]
        if len(cols) >= 2 and cols[0].isdigit():
            uuid_to_idx[cols[1]] = int(cols[0])

    procs: list[XPUProcessInfo] = []
    for line in apps_section.splitlines():
        s = line.strip()
        if not s or "no running processes" in s.lower():
            continue
        cols = [c.strip() for c in s.split(",")]
        if len(cols) < 4:
            continue
        gpu_uuid = cols[0]
        pid = _safe_int(cols[1])
        if pid <= 0:
            continue
        mem_mb = _safe_int(cols[2])
        proc_name = cols[3]
        procs.append(
            XPUProcessInfo(
                vendor="nvidia",
                device_index=uuid_to_idx.get(gpu_uuid, 0),
                pid=pid,
                process_name=proc_name,
                memory_used_mb=mem_mb,
            )
        )
    return procs


async def _collect_ascend_processes(executor: HostExecutor) -> list[XPUProcessInfo]:
    res = await executor.run("npu-smi info 2>/dev/null", timeout=10.0)
    if not res.ok or not res.stdout.strip():
        return []
    procs: list[XPUProcessInfo] = []
    for raw_line in res.stdout.splitlines():
        line = raw_line.strip()
        if m := _NPU_PROC_ROW_RE.match(line):
            npu_idx = int(m.group(1))
            pid = int(m.group(2))
            proc_name = m.group(3).strip()
            mem_mb = int(m.group(4))
            procs.append(
                XPUProcessInfo(
                    vendor="ascend",
                    device_index=npu_idx,
                    pid=pid,
                    process_name=proc_name,
                    memory_used_mb=mem_mb,
                )
            )
    return procs


async def collect_fast_telemetry(
    executor: HostExecutor,
    docker_runtimes: list[str] | None = None,
) -> FastTelemetryPayload:
    """Tier 1 (fast): Collect GPU/NPU utilization, memory, temp, power, and compute processes."""
    xpus = await detect_all_xpus(executor, docker_runtimes or [])
    raw_procs: list[XPUProcessInfo] = []

    active_vendors = {x.vendor for x in xpus if x.available}
    if "nvidia" in active_vendors:
        raw_procs.extend(await _collect_nvidia_processes(executor))
    if "ascend" in active_vendors:
        raw_procs.extend(await _collect_ascend_processes(executor))

    enriched_procs = await _enrich_processes(executor, raw_procs)
    return FastTelemetryPayload(xpu_summaries=xpus, xpu_processes=enriched_procs)


async def collect_medium_telemetry(
    executor: HostExecutor,
    *,
    os_family: str,
    state: TelemetrySamplingState,
    ssh_host: str = "",
    ssh_port: int = 22,
    ssh_user: str = "",
    proxy_jump: str = "",
    active_tunnels: list[ActiveTunnelSummary] | None = None,
) -> MediumTelemetryPayload:
    """Tier 2 (medium): Collect host CPU, load, memory, swap, network rates, and SSH telemetry."""
    tunnels = active_tunnels or []

    if os_family == "windows" and executor.is_local:
        import os

        return MediumTelemetryPayload(
            host_resources=HostResourceTelemetry(cpu_cores=os.cpu_count() or 0),
            ssh=SSHConnectionTelemetry(
                is_local=True,
                connected=True,
                rtt_ms=0.0,
                active_tunnels=tunnels,
            ),
        )

    if os_family == "macos":
        return await _collect_medium_macos(
            executor,
            state=state,
            ssh_host=ssh_host,
            ssh_port=ssh_port,
            ssh_user=ssh_user,
            proxy_jump=proxy_jump,
            active_tunnels=tunnels,
        )

    return await _collect_medium_linux(
        executor,
        state=state,
        ssh_host=ssh_host,
        ssh_port=ssh_port,
        ssh_user=ssh_user,
        proxy_jump=proxy_jump,
        active_tunnels=tunnels,
    )


async def _collect_medium_linux(
    executor: HostExecutor,
    *,
    state: TelemetrySamplingState,
    ssh_host: str,
    ssh_port: int,
    ssh_user: str,
    proxy_jump: str,
    active_tunnels: list[ActiveTunnelSummary],
) -> MediumTelemetryPayload:
    need_baseline = state.prev_cpu_total is None
    stat2_cmd = "sleep 0.15; head -n 1 /proc/stat; " if need_baseline else ""
    cmd = (
        "head -n 1 /proc/stat; "
        "echo '---STAT2---'; "
        f"{stat2_cmd}"
        "echo '---LOAD---'; cat /proc/loadavg 2>/dev/null; "
        "echo '---MEM---'; cat /proc/meminfo 2>/dev/null; "
        "echo '---UPTIME---'; cat /proc/uptime 2>/dev/null; "
        "echo '---NET---'; cat /proc/net/dev 2>/dev/null; "
        "echo '---NPROC---'; nproc 2>/dev/null || grep -c ^processor /proc/cpuinfo 2>/dev/null; "
        "echo '---WHO---'; who 2>/dev/null; "
        "echo '---DOCKER---'; docker ps -q 2>/dev/null | wc -l"
    )
    t0 = time.monotonic()
    res = await executor.run(cmd, timeout=12.0, use_docker_privilege=True)
    rtt_ms = round((time.monotonic() - t0) * 1000.0, 1)
    if not res.ok:
        raise RuntimeError(res.stderr.strip() or "Failed to collect Linux host telemetry")

    out = res.stdout
    stat1_txt, _, rest = out.partition("---STAT2---")
    stat2_txt, _, rest = rest.partition("---LOAD---")
    load_txt, _, rest = rest.partition("---MEM---")
    mem_txt, _, rest = rest.partition("---UPTIME---")
    uptime_txt, _, rest = rest.partition("---NET---")
    net_txt, _, rest = rest.partition("---NPROC---")
    nproc_txt, _, rest = rest.partition("---WHO---")
    who_txt, _, docker_txt = rest.partition("---DOCKER---")

    cpu_pct: float | None = None
    s1 = _parse_proc_stat_line(stat1_txt.strip().splitlines()[0] if stat1_txt.strip() else "")
    s2 = _parse_proc_stat_line(stat2_txt.strip().splitlines()[0] if stat2_txt.strip() else "")
    if s2 is not None and s1 is not None:
        dt = s2[0] - s1[0]
        di = s2[1] - s1[1]
        if dt > 0:
            cpu_pct = round(max(0.0, min(100.0, (1.0 - di / dt) * 100.0)), 1)
        state.prev_cpu_total, state.prev_cpu_idle = s2
    elif s1 is not None:
        if state.prev_cpu_total is not None and state.prev_cpu_idle is not None:
            dt = s1[0] - state.prev_cpu_total
            di = s1[1] - state.prev_cpu_idle
            if dt > 0:
                cpu_pct = round(max(0.0, min(100.0, (1.0 - di / dt) * 100.0)), 1)
        state.prev_cpu_total, state.prev_cpu_idle = s1

    load_parts = load_txt.strip().split()
    load_1m = _safe_float(load_parts[0]) if len(load_parts) > 0 else None
    load_5m = _safe_float(load_parts[1]) if len(load_parts) > 1 else None
    load_15m = _safe_float(load_parts[2]) if len(load_parts) > 2 else None

    mem_kv: dict[str, int] = {}
    for line in mem_txt.splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        num_s = v.strip().split()[0] if v.strip() else "0"
        mem_kv[k.strip()] = _safe_int(num_s) * 1024

    mem_total = mem_kv.get("MemTotal", 0)
    mem_avail = mem_kv.get("MemAvailable", mem_kv.get("MemFree", 0))
    mem_cached = mem_kv.get("Cached", 0) + mem_kv.get("Buffers", 0)
    mem_used = max(0, mem_total - mem_avail) if mem_total else 0
    swap_total = mem_kv.get("SwapTotal", 0)
    swap_free = mem_kv.get("SwapFree", 0)
    swap_used = max(0, swap_total - swap_free) if swap_total else 0

    uptime_sec = 0
    if up_parts := uptime_txt.strip().split():
        uptime_sec = _safe_int(up_parts[0])

    rx_total = 0
    tx_total = 0
    for line in net_txt.splitlines():
        if ":" not in line:
            continue
        iface, data = line.split(":", 1)
        iface_name = iface.strip()
        if any(iface_name.startswith(pref) for pref in _VIRTUAL_NET_PREFIXES):
            continue
        cols = data.split()
        if len(cols) >= 9:
            rx_total += _safe_int(cols[0])
            tx_total += _safe_int(cols[8])

    now_ts = time.monotonic()
    rx_bps: float | None = None
    tx_bps: float | None = None
    if (
        state.prev_net_rx is not None
        and state.prev_net_tx is not None
        and state.prev_net_ts is not None
        and now_ts > state.prev_net_ts
    ):
        elapsed = now_ts - state.prev_net_ts
        if rx_total >= state.prev_net_rx:
            rx_bps = round((rx_total - state.prev_net_rx) / elapsed, 1)
        if tx_total >= state.prev_net_tx:
            tx_bps = round((tx_total - state.prev_net_tx) / elapsed, 1)
    state.prev_net_rx = rx_total
    state.prev_net_tx = tx_total
    state.prev_net_ts = now_ts

    cpu_cores = _safe_int(nproc_txt.strip().splitlines()[0] if nproc_txt.strip() else "0")
    running_containers: int | None = None
    if docker_txt.strip().isdigit():
        running_containers = int(docker_txt.strip())

    sessions = _parse_who_sessions(who_txt)

    return MediumTelemetryPayload(
        host_resources=HostResourceTelemetry(
            cpu_usage_pct=cpu_pct,
            cpu_cores=cpu_cores,
            load_1m=load_1m,
            load_5m=load_5m,
            load_15m=load_15m,
            memory_total_bytes=mem_total,
            memory_used_bytes=mem_used,
            memory_available_bytes=mem_avail,
            memory_cached_bytes=mem_cached,
            swap_total_bytes=swap_total,
            swap_used_bytes=swap_used,
            net_rx_bps=rx_bps,
            net_tx_bps=tx_bps,
            uptime_seconds=uptime_sec,
            running_containers_count=running_containers,
        ),
        ssh=SSHConnectionTelemetry(
            is_local=executor.is_local,
            connected=True,
            rtt_ms=0.0 if executor.is_local else rtt_ms,
            ssh_host=ssh_host,
            ssh_port=ssh_port,
            ssh_user=ssh_user,
            proxy_jump=proxy_jump,
            active_sessions=sessions,
            active_tunnels=active_tunnels,
        ),
    )


async def _collect_medium_macos(
    executor: HostExecutor,
    *,
    state: TelemetrySamplingState,
    ssh_host: str,
    ssh_port: int,
    ssh_user: str,
    proxy_jump: str,
    active_tunnels: list[ActiveTunnelSummary],
) -> MediumTelemetryPayload:
    cmd = (
        "sysctl -n hw.ncpu hw.memsize vm.loadavg vm.swapusage kern.boottime; "
        "echo '---VMSTAT---'; vm_stat; "
        "echo '---TOP---'; top -l 1 -n 0 | head -n 12; "
        "echo '---NET---'; netstat -ib; "
        "echo '---WHO---'; who 2>/dev/null; "
        "echo '---DOCKER---'; docker ps -q 2>/dev/null | wc -l"
    )
    t0 = time.monotonic()
    res = await executor.run(cmd, timeout=12.0)
    rtt_ms = round((time.monotonic() - t0) * 1000.0, 1)
    if not res.ok:
        raise RuntimeError(res.stderr.strip() or "Failed to collect macOS host telemetry")

    sys_txt, _, rest = res.stdout.partition("---VMSTAT---")
    vm_txt, _, rest = rest.partition("---TOP---")
    top_txt, _, rest = rest.partition("---NET---")
    net_txt, _, rest = rest.partition("---WHO---")
    who_txt, _, docker_txt = rest.partition("---DOCKER---")

    sys_lines = [ln.strip() for ln in sys_txt.splitlines() if ln.strip()]
    cpu_cores = _safe_int(sys_lines[0]) if len(sys_lines) > 0 else 0
    mem_total = _safe_int(sys_lines[1]) if len(sys_lines) > 1 else 0

    load_1m = load_5m = load_15m = None
    if len(sys_lines) > 2:
        nums = re.findall(r"[-+]?\d+(?:\.\d+)?", sys_lines[2])
        if len(nums) >= 3:
            load_1m, load_5m, load_15m = float(nums[0]), float(nums[1]), float(nums[2])

    swap_total = swap_used = 0
    if len(sys_lines) > 3:
        if m := re.search(r"total\s*=\s*([\d.]+)M", sys_lines[3]):
            swap_total = int(float(m.group(1)) * 1024 * 1024)
        if m := re.search(r"used\s*=\s*([\d.]+)M", sys_lines[3]):
            swap_used = int(float(m.group(1)) * 1024 * 1024)

    uptime_sec = 0
    if len(sys_lines) > 4:
        if m := re.search(r"sec\s*=\s*(\d+)", sys_lines[4]):
            boot_sec = int(m.group(1))
            uptime_sec = max(0, int(time.time()) - boot_sec)

    page_size = 4096
    if m := re.search(r"page size of (\d+) bytes", vm_txt):
        page_size = int(m.group(1))
    vm_pages: dict[str, int] = {}
    for line in vm_txt.splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        val_s = v.strip().rstrip(".")
        if val_s.isdigit():
            vm_pages[k.strip()] = int(val_s)

    mem_active = vm_pages.get("Pages active", 0) * page_size
    mem_wired = vm_pages.get("Pages wired down", 0) * page_size
    mem_comp = vm_pages.get("Pages occupied by compressor", 0) * page_size
    mem_used = mem_active + mem_wired + mem_comp
    mem_avail = max(0, mem_total - mem_used) if mem_total else 0
    mem_cached = vm_pages.get("File-backed pages", 0) * page_size

    cpu_pct: float | None = None
    if m := re.search(r"([\d.]+)%\s*idle", top_txt):
        cpu_pct = round(max(0.0, min(100.0, 100.0 - float(m.group(1)))), 1)

    rx_total = tx_total = 0
    seen_ifaces: set[str] = set()
    for line in net_txt.splitlines():
        cols = line.split()
        if len(cols) >= 10 and cols[0].startswith("en") and "<Link#" in line and cols[0] not in seen_ifaces:
            seen_ifaces.add(cols[0])
            rx_total += _safe_int(cols[6])
            tx_total += _safe_int(cols[9])

    now_ts = time.monotonic()
    rx_bps: float | None = None
    tx_bps: float | None = None
    if (
        state.prev_net_rx is not None
        and state.prev_net_tx is not None
        and state.prev_net_ts is not None
        and now_ts > state.prev_net_ts
    ):
        elapsed = now_ts - state.prev_net_ts
        if rx_total >= state.prev_net_rx:
            rx_bps = round((rx_total - state.prev_net_rx) / elapsed, 1)
        if tx_total >= state.prev_net_tx:
            tx_bps = round((tx_total - state.prev_net_tx) / elapsed, 1)
    state.prev_net_rx = rx_total
    state.prev_net_tx = tx_total
    state.prev_net_ts = now_ts

    running_containers: int | None = None
    if docker_txt.strip().isdigit():
        running_containers = int(docker_txt.strip())

    return MediumTelemetryPayload(
        host_resources=HostResourceTelemetry(
            cpu_usage_pct=cpu_pct,
            cpu_cores=cpu_cores,
            load_1m=load_1m,
            load_5m=load_5m,
            load_15m=load_15m,
            memory_total_bytes=mem_total,
            memory_used_bytes=mem_used,
            memory_available_bytes=mem_avail,
            memory_cached_bytes=mem_cached,
            swap_total_bytes=swap_total,
            swap_used_bytes=swap_used,
            net_rx_bps=rx_bps,
            net_tx_bps=tx_bps,
            uptime_seconds=uptime_sec,
            running_containers_count=running_containers,
        ),
        ssh=SSHConnectionTelemetry(
            is_local=executor.is_local,
            connected=True,
            rtt_ms=0.0 if executor.is_local else rtt_ms,
            ssh_host=ssh_host,
            ssh_port=ssh_port,
            ssh_user=ssh_user,
            proxy_jump=proxy_jump,
            active_sessions=_parse_who_sessions(who_txt),
            active_tunnels=active_tunnels,
        ),
    )


def _parse_who_sessions(who_txt: str) -> list[SSHSessionInfo]:
    sessions: list[SSHSessionInfo] = []
    for line in who_txt.splitlines():
        s = line.strip()
        if not s:
            continue
        parts = s.split()
        if len(parts) < 2:
            continue
        user = parts[0]
        tty = parts[1]
        from_host = ""
        if m := re.search(r"\(([^)]+)\)\s*$", s):
            from_host = m.group(1)
        login_at = " ".join(parts[2:4]) if len(parts) >= 4 else ""
        sessions.append(
            SSHSessionInfo(user=user, tty=tty, from_host=from_host, login_at=login_at)
        )
    return sessions


async def collect_slow_telemetry(
    executor: HostExecutor,
    *,
    os_family: str,
    role_paths: dict[str, list[str]] | None = None,
) -> SlowTelemetryPayload:
    """Tier 3 (slow): Collect local disks and NFS/BeeGFS/Lustre network storage with timeout isolation."""
    roles = role_paths or {"系统根分区": ["/"]}

    if os_family == "windows" and executor.is_local:
        import shutil

        usage = shutil.disk_usage("C:\\")
        pct = round((usage.used / usage.total) * 100.0, 1) if usage.total else 0.0
        return SlowTelemetryPayload(
            storage_mounts=[
                StorageMountInfo(
                    mount_point="C:\\",
                    device="C:",
                    fs_type="ntfs",
                    is_network=False,
                    total_bytes=usage.total,
                    used_bytes=usage.used,
                    free_bytes=usage.free,
                    usage_pct=pct,
                    status="ok",
                    role_tags=["系统根分区"],
                )
            ]
        )

    if os_family == "macos":
        return await _collect_slow_macos(executor, roles)

    return await _collect_slow_linux(executor, roles)


async def _collect_slow_linux(
    executor: HostExecutor,
    role_paths: dict[str, list[str]],
) -> SlowTelemetryPayload:
    mounts_res = await executor.run("cat /proc/mounts 2>/dev/null", timeout=8.0)
    if not mounts_res.ok:
        return SlowTelemetryPayload()

    mount_meta: dict[str, tuple[str, str, bool]] = {}
    for line in mounts_res.stdout.splitlines():
        cols = line.split()
        if len(cols) < 3:
            continue
        device, mnt, fstype = cols[0], cols[1].replace("\\040", " "), cols[2]
        if fstype.lower() in _PSEUDO_FS_TYPES:
            continue
        if mnt.startswith("/var/lib/docker/") or mnt.startswith("/run/docker/"):
            continue
        is_net = _is_network_mount(device, fstype)
        mount_meta[mnt] = (device, fstype, is_net)

    local_mounts = [m for m, (_, _, is_net) in mount_meta.items() if not is_net]
    net_mounts = [m for m, (_, _, is_net) in mount_meta.items() if is_net]

    # Resolve role paths to longest matching mount points
    all_mount_points = list(mount_meta.keys())
    resolved_roles: dict[str, list[str]] = {}
    for role, paths in role_paths.items():
        resolved_list: list[str] = []
        for p in paths:
            best = _resolve_longest_mount(p, all_mount_points)
            if best:
                resolved_list.append(best)
        if resolved_list:
            resolved_roles[role] = resolved_list

    results: dict[str, StorageMountInfo] = {}

    if local_mounts:
        df_local = await executor.run("df -P -k -l 2>/dev/null", timeout=8.0)
        if df_local.ok:
            for line in df_local.stdout.splitlines()[1:]:
                cols = line.split()
                if len(cols) < 6:
                    continue
                total_k, used_k, avail_k = _safe_int(cols[1]), _safe_int(cols[2]), _safe_int(cols[3])
                mnt = " ".join(cols[5:])
                if mnt not in mount_meta:
                    continue
                dev, fstype, is_net = mount_meta[mnt]
                if is_net:
                    continue
                total_b = total_k * 1024
                used_b = used_k * 1024
                free_b = avail_k * 1024
                pct = round((used_b / total_b) * 100.0, 1) if total_b > 0 else 0.0
                results[mnt] = StorageMountInfo(
                    mount_point=mnt,
                    device=dev,
                    fs_type=fstype,
                    is_network=False,
                    total_bytes=total_b,
                    used_bytes=used_b,
                    free_bytes=free_b,
                    usage_pct=pct,
                    status="ok",
                    role_tags=_match_role_tags(mnt, resolved_roles),
                )

    if net_mounts:
        # Probe each network mount point individually with a 3s timeout guard
        parts_cmd = []
        for idx, mnt in enumerate(net_mounts):
            q = shlex.quote(mnt)
            parts_cmd.append(
                f"echo '===NETMNT:{idx}==='; "
                f"if command -v timeout >/dev/null 2>&1; then "
                f"timeout 3 df -P -k {q} 2>&1; echo \"__RC:$?\"; "
                f"else df -P -k {q} 2>&1; echo \"__RC:$?\"; fi"
            )
        net_res = await executor.run("; ".join(parts_cmd), timeout=max(10.0, 4.0 * len(net_mounts)))
        blocks = net_res.stdout.split("===NETMNT:")
        for block in blocks[1:]:
            hdr, _, body = block.partition("===")
            if not hdr.strip().isdigit():
                continue
            idx = int(hdr.strip())
            if idx >= len(net_mounts):
                continue
            mnt = net_mounts[idx]
            dev, fstype, _ = mount_meta[mnt]
            rc = 1
            data_lines: list[str] = []
            for ln in body.splitlines():
                if ln.startswith("__RC:"):
                    rc = _safe_int(ln[5:], 1)
                elif ln.strip():
                    data_lines.append(ln.strip())

            tags = _match_role_tags(mnt, resolved_roles)
            if rc == 124:
                results[mnt] = StorageMountInfo(
                    mount_point=mnt,
                    device=dev,
                    fs_type=fstype,
                    is_network=True,
                    status="timeout",
                    role_tags=tags,
                    error="存储响应超时 (>3s)",
                )
            elif rc != 0 or len(data_lines) < 2:
                results[mnt] = StorageMountInfo(
                    mount_point=mnt,
                    device=dev,
                    fs_type=fstype,
                    is_network=True,
                    status="error",
                    role_tags=tags,
                    error=data_lines[-1] if data_lines else "df failed",
                )
            else:
                cols = data_lines[-1].split()
                if len(cols) >= 6:
                    total_b = _safe_int(cols[1]) * 1024
                    used_b = _safe_int(cols[2]) * 1024
                    free_b = _safe_int(cols[3]) * 1024
                    pct = round((used_b / total_b) * 100.0, 1) if total_b > 0 else 0.0
                    results[mnt] = StorageMountInfo(
                        mount_point=mnt,
                        device=dev,
                        fs_type=fstype,
                        is_network=True,
                        total_bytes=total_b,
                        used_bytes=used_b,
                        free_bytes=free_b,
                        usage_pct=pct,
                        status="ok",
                        role_tags=tags,
                    )

    ordered = sorted(
        results.values(),
        key=lambda m: (m.is_network, m.mount_point != "/", m.mount_point),
    )
    return SlowTelemetryPayload(storage_mounts=ordered)


async def _collect_slow_macos(
    executor: HostExecutor,
    role_paths: dict[str, list[str]],
) -> SlowTelemetryPayload:
    res = await executor.run("df -P -k; echo '---MOUNT---'; mount", timeout=8.0)
    if not res.ok:
        return SlowTelemetryPayload()
    df_txt, _, mnt_txt = res.stdout.partition("---MOUNT---")

    fs_map: dict[str, str] = {}
    for line in mnt_txt.splitlines():
        if m := re.search(r" on (.+?) \(([^,)]+)", line):
            fs_map[m.group(1)] = m.group(2)

    mounts: list[StorageMountInfo] = []
    for line in df_txt.splitlines()[1:]:
        cols = line.split()
        if len(cols) < 6:
            continue
        dev = cols[0]
        total_b = _safe_int(cols[1]) * 1024
        used_b = _safe_int(cols[2]) * 1024
        free_b = _safe_int(cols[3]) * 1024
        mnt = " ".join(cols[5:])
        if any(mnt == p or mnt.startswith(p + "/") for p in _MACOS_SKIP_MOUNTS):
            continue
        fstype = fs_map.get(mnt, "apfs")
        is_net = _is_network_mount(dev, fstype)
        pct = round((used_b / total_b) * 100.0, 1) if total_b > 0 else 0.0
        mounts.append(
            StorageMountInfo(
                mount_point=mnt,
                device=dev,
                fs_type=fstype,
                is_network=is_net,
                total_bytes=total_b,
                used_bytes=used_b,
                free_bytes=free_b,
                usage_pct=pct,
                status="ok",
                role_tags=["系统根分区"] if mnt == "/" else [],
            )
        )
    return SlowTelemetryPayload(storage_mounts=mounts)


def detect_runtime_os_family(os_family_hint: str | None) -> str:
    if os_family_hint:
        return os_family_hint
    sys_name = platform.system().lower()
    if sys_name == "darwin":
        return "macos"
    if sys_name == "windows":
        return "windows"
    return "linux"
