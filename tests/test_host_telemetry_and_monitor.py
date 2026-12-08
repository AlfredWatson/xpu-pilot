"""Tests for 3-tier host telemetry collection, process enrichment, storage isolation, and on-demand monitoring."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path

from fastapi.testclient import TestClient

from xpu_pilot.api.app import create_app
from xpu_pilot.configs.global_settings import GlobalSettingsManager
from xpu_pilot.core.crypto import SecretBox
from xpu_pilot.core.paths import resolve_workspace
from xpu_pilot.db.session import Database
from xpu_pilot.executors.base import CmdResult, ProgressCallback
from xpu_pilot.probe.telemetry import (
    TelemetrySamplingState,
    collect_fast_telemetry,
    collect_medium_telemetry,
    collect_slow_telemetry,
)
from xpu_pilot.services.host_monitor import HostMonitorService
from xpu_pilot.services.host_service import HostService
from xpu_pilot.services.tunnel_manager import SSHTunnelManager


class MockTelemetryExecutor:
    """In-memory HostExecutor stub recording executed commands."""

    def __init__(self, responses: list[tuple[str, CmdResult]], *, host_id: str = "ssh-test", is_local: bool = False) -> None:
        self.host_id = host_id
        self.is_local = is_local
        self._responses = responses
        self.commands: list[str] = []

    async def run(
        self,
        cmd: str,
        *,
        timeout: float | None = 30.0,
        use_docker_privilege: bool = False,
    ) -> CmdResult:
        self.commands.append(cmd)
        for substr, res in self._responses:
            if substr in cmd:
                return res
        return CmdResult(exit_code=1, stdout="", stderr=f"Unmocked: {cmd}")

    async def stream(self, cmd: str, *, use_docker_privilege: bool = False) -> AsyncIterator[str]:
        if False:
            yield ""

    async def disk_free_bytes(self, target_dir: str) -> int:
        return 50 * 1024**3

    async def upload_file_resumable(
        self,
        local_path: Path,
        remote_path: str,
        progress_cb: ProgressCallback | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> None:
        return None

    async def sync_dir_resumable(
        self,
        local_dir: Path,
        remote_dir: str,
        progress_cb: ProgressCallback | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> None:
        return None

    async def close(self) -> None:
        return None


async def test_fast_telemetry_nvidia_processes_and_metrics() -> None:
    executor = MockTelemetryExecutor(
        responses=[
            (
                "--query-gpu=index,uuid",
                CmdResult(
                    0,
                    "0, GPU-aaaa-0000\n1, GPU-bbbb-1111\n---APPS---\n"
                    "GPU-bbbb-1111, 24501, 41234, python3\n",
                    "",
                ),
            ),
            (
                "nvidia-smi --query-gpu=index,name",
                CmdResult(
                    0,
                    "0, NVIDIA A100-SXM4-80GB, 81920, 512, 5, 550.54.15, 38, 62.5, 400.0, 2, [N/A]\n"
                    "1, NVIDIA A100-SXM4-80GB, 81920, 41234, 87, 550.54.15, 67, 310.2, 400.0, 64, [N/A]\n",
                    "",
                ),
            ),
            ("npu-smi info", CmdResult(1, "", "not found")),
            (
                "ps -ww -o pid=,user:64=",
                CmdResult(
                    0,
                    "  24501 alice_ml_user   3665 01:01:05 python3 -m vllm.entrypoints.openai.api_server --model /data/models/Qwen3 --tp 1\n"
                    "---CGROUP---\n"
                    "===PID:24501===\n"
                    "12:memory:/docker/abcdef1234567890abcdef1234567890\n",
                    "",
                ),
            ),
        ]
    )

    fast = await collect_fast_telemetry(executor, docker_runtimes=["runc", "nvidia"])
    nv = next(x for x in fast.xpu_summaries if x.vendor == "nvidia")
    assert nv.available is True
    assert nv.devices[1].temperature_c == 67.0
    assert nv.devices[1].power_draw_w == 310.2
    assert nv.devices[1].power_limit_w == 400.0
    assert nv.devices[1].fan_speed_pct is None

    assert len(fast.xpu_processes) == 1
    proc = fast.xpu_processes[0]
    assert proc.vendor == "nvidia"
    assert proc.device_index == 1
    assert proc.pid == 24501
    assert proc.user == "alice_ml_user"
    assert proc.memory_used_mb == 41234
    assert proc.elapsed_seconds == 3665
    assert proc.elapsed_str == "01:01:05"
    assert "--model /data/models/Qwen3" in proc.command
    assert proc.container_hint == "abcdef123456"


async def test_fast_telemetry_ascend_processes_and_metrics() -> None:
    npu_txt = """+------------------------------------------------------------------------------------------------+
| npu-smi 24.1.rc2                 Version: 24.1.rc2                                             |
+---------------------------+---------------+----------------------------------------------------+
| NPU   Name                | Health        | Power(W)    Temp(C)           Hugepages-Usage(page)|
| Chip                      | Bus-Id        | AICore(%)   Memory-Usage(MB)  HBM-Usage(MB)        |
+===========================+===============+====================================================+
| 0     910B3               | OK            | 185.4       54                0    / 0             |
| 0     0                   | 0000:C1:00.0  | 78          2400 / 15000      52000 / 65536        |
+===========================+===============+====================================================+
| NPU   Chip                | Process id    | Process name             | Process memory(MB)      |
+===========================+===============+====================================================+
| 0     0                   | 88912         | vllm-ascend              | 51200                   |
+===========================+===============+====================================================+
"""
    executor = MockTelemetryExecutor(
        responses=[
            ("nvidia-smi", CmdResult(1, "", "not found")),
            ("npu-smi info", CmdResult(0, f"{npu_txt}\n---DEV---\n/dev/davinci0\n---DRV---\nDRIVER_OK\n", "")),
            (
                "ps -ww -o pid=,user:64=",
                CmdResult(
                    0,
                    "88912 ascend_user 1200 20:00 vllm serve /models/Qwen2.5-32B --tensor-parallel-size 1\n"
                    "---CGROUP---\n"
                    "===PID:88912===\n",
                    "",
                ),
            ),
        ]
    )

    fast = await collect_fast_telemetry(executor, docker_runtimes=["ascend"])
    ascend = next(x for x in fast.xpu_summaries if x.vendor == "ascend")
    assert ascend.devices[0].utilization_pct == 78.0
    assert ascend.devices[0].temperature_c == 54.0
    assert ascend.devices[0].power_draw_w == 185.4
    assert ascend.devices[0].health == "OK"

    assert len(fast.xpu_processes) == 1
    p = fast.xpu_processes[0]
    assert p.vendor == "ascend"
    assert p.device_index == 0
    assert p.pid == 88912
    assert p.user == "ascend_user"
    assert p.memory_used_mb == 51200
    assert "vllm serve /models/Qwen2.5-32B" in p.command


async def test_medium_and_slow_telemetry_linux_with_nfs_timeout_isolation() -> None:
    medium_out = (
        "cpu  1000 0 500 8500 0 0 0 0 0 0\n"
        "---STAT2---\n"
        "cpu  1060 0 520 8520 0 0 0 0 0 0\n"
        "---LOAD---\n"
        "4.12 3.80 2.95 2/512 9981\n"
        "---MEM---\n"
        "MemTotal:       134217728 kB\n"
        "MemAvailable:    67108864 kB\n"
        "Cached:          16777216 kB\n"
        "Buffers:          1048576 kB\n"
        "SwapTotal:        8388608 kB\n"
        "SwapFree:         6291456 kB\n"
        "---UPTIME---\n"
        "86400.25 123456.00\n"
        "---NET---\n"
        "Inter-|   Receive                                                |  Transmit\n"
        "  lo: 1000 10 0 0 0 0 0 0 1000 10 0 0 0 0 0 0\n"
        "eth0: 10485760 100 0 0 0 0 0 0 2097152 100 0 0 0 0 0 0\n"
        "---NPROC---\n"
        "64\n"
        "---WHO---\n"
        "ops      pts/0        2026-12-08 10:00 (10.10.1.5)\n"
        "---DOCKER---\n"
        "3\n"
    )
    mounts_out = (
        "/dev/nvme0n1p1 / xfs rw,relatime 0 0\n"
        "10.0.0.10:/beegfs /beegfs beegfs rw 0 0\n"
        "10.0.0.20:/share /mnt/dead_nfs nfs4 rw 0 0\n"
        "tmpfs /run tmpfs rw 0 0\n"
    )
    df_local_out = (
        "Filesystem 1024-blocks Used Available Capacity Mounted on\n"
        "/dev/nvme0n1p1 104857600 52428800 52428800 50% /\n"
    )
    net_df_out = (
        "===NETMNT:0===\n"
        "Filesystem 1024-blocks Used Available Capacity Mounted on\n"
        "10.0.0.10:/beegfs 1073741824 214748364 858993460 20% /beegfs\n"
        "__RC:0\n"
        "===NETMNT:1===\n"
        "__RC:124\n"
    )

    executor = MockTelemetryExecutor(
        responses=[
            ("head -n 1 /proc/stat", CmdResult(0, medium_out, "")),
            ("cat /proc/mounts", CmdResult(0, mounts_out, "")),
            ("df -P -k -l", CmdResult(0, df_local_out, "")),
            ("===NETMNT:", CmdResult(0, net_df_out, "")),
        ]
    )

    state = TelemetrySamplingState()
    med = await collect_medium_telemetry(
        executor,
        os_family="linux",
        state=state,
        ssh_host="10.0.0.5",
        ssh_port=22,
        ssh_user="ops",
    )
    assert med.host_resources.cpu_usage_pct == 80.0
    assert med.host_resources.cpu_cores == 64
    assert med.host_resources.load_1m == 4.12
    assert med.host_resources.running_containers_count == 3
    assert med.ssh.connected is True
    assert med.ssh.active_sessions[0].user == "ops"
    assert med.ssh.active_sessions[0].from_host == "10.10.1.5"

    slow = await collect_slow_telemetry(
        executor,
        os_family="linux",
        role_paths={"系统根分区": ["/"], "模型目录": ["/beegfs/models"]},
    )
    by_mnt = {m.mount_point: m for m in slow.storage_mounts}
    assert "/" in by_mnt
    assert by_mnt["/"].is_network is False
    assert "系统根分区" in by_mnt["/"].role_tags

    assert "/beegfs" in by_mnt
    assert by_mnt["/beegfs"].is_network is True
    assert by_mnt["/beegfs"].fs_type == "beegfs"
    assert by_mnt["/beegfs"].status == "ok"
    assert "模型目录" in by_mnt["/beegfs"].role_tags

    assert "/mnt/dead_nfs" in by_mnt
    assert by_mnt["/mnt/dead_nfs"].is_network is True
    assert by_mnt["/mnt/dead_nfs"].status == "timeout"


async def test_host_monitor_reference_counting_and_zero_idle_polling(tmp_path: Path) -> None:
    paths = resolve_workspace(tmp_path)
    secret_box = SecretBox(paths.master_key_file)
    settings_mgr = GlobalSettingsManager(paths.settings_file, secret_box)
    db = Database(paths.db_file)
    await db.init_schema()

    hosts = HostService(db, secret_box, settings_mgr)
    await hosts.ensure_local_host()
    tunnels = SSHTunnelManager(hosts)
    monitor = HostMonitorService(hosts, settings_mgr, tunnels)

    # Zero polling by default
    assert monitor.active_host_ids == []

    q1: asyncio.Queue[dict] = asyncio.Queue(maxsize=20)
    await monitor.set_subscriptions(q1, ["local"])
    assert monitor.active_host_ids == ["local"]

    # Wait briefly for initial push
    msg = await asyncio.wait_for(q1.get(), timeout=5.0)
    assert msg["type"] == "telemetry"
    assert msg["host_id"] == "local"

    # Unsubscribing stops background loops immediately
    await monitor.set_subscriptions(q1, [])
    assert monitor.active_host_ids == []

    await monitor.stop_all()
    await hosts.close_all()
    await db.close()


def test_ws_monitor_and_telemetry_rest_api(tmp_path: Path) -> None:
    app = create_app(workspace=tmp_path, start_poller=False)
    with TestClient(app) as client:
        # REST one-shot telemetry
        r = client.get("/api/hosts/local/telemetry?tiers=medium,slow")
        assert r.status_code == 200
        body = r.json()
        assert body["host_id"] == "local"
        assert "host_resources" in body
        assert "storage_mounts" in body

        # WebSocket subscribe & unsubscribe
        with client.websocket_connect("/api/hosts/ws/monitor") as ws:
            ws.send_text(json.dumps({"action": "subscribe", "host_ids": ["local"]}))
            ev = ws.receive_json()
            assert ev["type"] == "telemetry"
            assert ev["host_id"] == "local"

            ws.send_text(json.dumps({"action": "subscribe", "host_ids": []}))
