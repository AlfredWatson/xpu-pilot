"""Unit tests for OS/Kylin, NVIDIA/Ascend XPU, and Docker inference image probers."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path

from xpu_pilot.executors.base import CmdResult, ProgressCallback
from xpu_pilot.probe.docker_prober import classify_image_engine, probe_host


class FakeExecutor:
    """In-memory mock HostExecutor for testing host probes."""

    def __init__(self, responses: dict[str, CmdResult], host_id: str = "fake-host") -> None:
        self.host_id = host_id
        self.is_local = False
        self._responses = responses

    async def run(
        self,
        cmd: str,
        *,
        timeout: float | None = 30.0,
        use_docker_privilege: bool = False,
    ) -> CmdResult:
        for prefix, result in self._responses.items():
            if prefix in cmd:
                return result
        return CmdResult(exit_code=1, stdout="", stderr=f"Unmocked command: {cmd}")

    async def stream(
        self,
        cmd: str,
        *,
        use_docker_privilege: bool = False,
    ) -> AsyncIterator[str]:
        if False:
            yield ""

    async def disk_free_bytes(self, target_dir: str) -> int:
        return 100 * 1024**3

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


def test_classify_image_engine_priority() -> None:
    assert classify_image_engine("quay.io/ascend/vllm-ascend:v0.7.3-openeuler") == "vllm-ascend"
    assert classify_image_engine("vllm/vllm-openai:v0.7.3") == "vllm"
    assert classify_image_engine("lmsysorg/sglang:v0.4.3.post2-cu124") == "sglang"
    assert classify_image_engine("harbor.corp.local/ai/custom-runtime:v1") is None


async def test_probe_kylin_ascend_host() -> None:
    npu_smi_output = """+------------------------------------------------------------------------------------------------+
| npu-smi 24.1.rc2                 Version: 24.1.rc2                                             |
+---------------------------+---------------+----------------------------------------------------+
| NPU   Name                | Health        | Power(W)    Temp(C)           Hugepages-Usage(page)|
| Chip                      | Bus-Id        | AICore(%)   Memory-Usage(MB)  HBM-Usage(MB)        |
+===========================+===============+====================================================+
| 0     910B3               | OK            | 71.2        41                0    / 0             |
| 0     0                   | 0000:C1:00.0  | 0           1200 / 15000      2048 / 65536         |
+===========================+===============+====================================================+
| 1     910B3               | OK            | 70.1        40                0    / 0             |
| 1     0                   | 0000:C2:00.0  | 0           1100 / 15000      1024 / 65536         |
+===========================+===============+====================================================+
"""
    docker_info_json = json.dumps(
        {
            "OSType": "linux",
            "Architecture": "aarch64",
            "ServerVersion": "24.0.9",
            "Runtimes": {"runc": {}, "ascend": {}},
        }
    )
    img1 = json.dumps(
        {
            "Repository": "quay.io/ascend/vllm-ascend",
            "Tag": "v0.7.3",
            "ID": "sha256:111",
            "Size": "18.5GB",
            "CreatedSince": "2 days ago",
        }
    )
    img2 = json.dumps(
        {
            "Repository": "harbor.corp.local/team/my-infer",
            "Tag": "latest",
            "ID": "sha256:222",
            "Size": "12.0GB",
            "CreatedSince": "1 day ago",
        }
    )

    executor = FakeExecutor(
        responses={
            "uname -s": CmdResult(0, "Linux\naarch64\n4.19.90-89.11.v2401.ky10.aarch64\n", ""),
            "cat /etc/os-release": CmdResult(
                0,
                'PRETTY_NAME="Kylin Linux Advanced Server V10 (Lance)"\nID="kylin"\n'
                "---KYINFO---\n"
                "name=Kylin Linux Advanced Server\nmilestone=V10-SP3-2403\n"
                "---KYLIN_REL---\n",
                "",
            ),
            "nproc": CmdResult(0, "128\n549755813888 500000000000\n", ""),
            "df -k -P": CmdResult(0, "104857600 83886080\n", ""),
            "command -v docker": CmdResult(0, "/usr/bin/docker\n", ""),
            "docker info": CmdResult(0, docker_info_json + "\n", ""),
            "docker images": CmdResult(0, f"{img1}\n{img2}\n", ""),
            "docker ps -a": CmdResult(0, "", ""),
            "nvidia-smi": CmdResult(1, "", "not found"),
            "npu-smi info": CmdResult(
                0,
                f"{npu_smi_output}\n---DEV---\n/dev/davinci0\n/dev/davinci1\n---DRV---\nDRIVER_OK\n",
                "",
            ),
        },
        host_id="kylin-910b",
    )

    snap = await probe_host(
        executor,
        manual_tags={"harbor.corp.local/team/my-infer:latest": "vllm-ascend"},
    )
    assert snap.system.os_family == "kylin"
    assert snap.system.oci_platform == "linux/arm64"
    assert snap.system.cpu_cores == 128

    ascend = next(x for x in snap.xpu_summaries if x.vendor == "ascend")
    assert ascend.available is True
    assert ascend.runtime_ready is True
    assert len(ascend.devices) == 2
    assert ascend.devices[0].name == "Ascend 910B3"
    assert ascend.devices[0].memory_total_mb == 65536
    assert ascend.devices[0].memory_used_mb == 2048

    assert len(snap.docker.images) == 2
    assert snap.docker.images[0].effective_engine == "vllm-ascend"
    assert snap.docker.images[1].manual_engine == "vllm-ascend"
    assert snap.docker.images[1].effective_engine == "vllm-ascend"


async def test_probe_linux_nvidia_host() -> None:
    docker_info_json = json.dumps(
        {
            "OSType": "linux",
            "Architecture": "x86_64",
            "ServerVersion": "27.1.1",
            "Runtimes": {"runc": {}, "nvidia": {}},
        }
    )
    executor = FakeExecutor(
        responses={
            "uname -s": CmdResult(0, "Linux\nx86_64\n6.8.0-45-generic\n", ""),
            "cat /etc/os-release": CmdResult(
                0,
                'PRETTY_NAME="Ubuntu 22.04.5 LTS"\nID=ubuntu\nVERSION_ID="22.04"\n'
                "---KYINFO---\n---KYLIN_REL---\n",
                "",
            ),
            "nproc": CmdResult(0, "64\n274877906944 250000000000\n", ""),
            "df -k -P": CmdResult(0, "104857600 83886080\n", ""),
            "command -v docker": CmdResult(0, "/usr/bin/docker\n", ""),
            "docker info": CmdResult(0, docker_info_json + "\n", ""),
            "docker images": CmdResult(0, "", ""),
            "docker ps -a": CmdResult(
                0,
                json.dumps(
                    {
                        "ID": "abc123",
                        "Names": "other-vllm",
                        "Image": "vllm/vllm-openai:latest",
                        "Status": "Up 2 hours",
                        "Ports": "0.0.0.0:8000->8000/tcp",
                        "Labels": "",
                    }
                )
                + "\n",
                "",
            ),
            "nvidia-smi": CmdResult(
                0,
                "0, NVIDIA A100-SXM4-80GB, 81920, 4096, 12, 550.54.15\n"
                "1, NVIDIA A100-SXM4-80GB, 81920, 0, 0, 550.54.15\n",
                "",
            ),
            "npu-smi info": CmdResult(0, "\n---DEV---\n\n---DRV---\n", ""),
        },
        host_id="ubuntu-a100",
    )

    snap = await probe_host(executor)
    assert snap.system.os_family == "linux"
    assert snap.system.oci_platform == "linux/amd64"
    nv = next(x for x in snap.xpu_summaries if x.vendor == "nvidia")
    assert nv.available is True
    assert nv.runtime_ready is True
    assert len(nv.devices) == 2
    assert nv.devices[0].memory_total_mb == 81920
    assert snap.docker.running_containers[0].ports == [8000]
