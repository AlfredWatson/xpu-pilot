"""Docker engine, runtime, running container occupancy, and inference image probing."""

from __future__ import annotations

import json
import re

from xpu_pilot.executors.base import HostExecutor
from xpu_pilot.probe.schemas import (
    DockerEnvironmentInfo,
    DockerImageInfo,
    ExistingContainerOccupancy,
    HostProbeSnapshot,
)
from xpu_pilot.probe.system_prober import normalize_oci_arch, probe_system
from xpu_pilot.probe.xpu.registry import detect_all_xpus

_HOST_PORT_RE = re.compile(r":(\d+)->")

DEFAULT_ENGINE_IMAGE_RULES: dict[str, list[str]] = {
    "vllm-ascend": ["vllm-ascend", "vllm_ascend"],
    "vllm": ["vllm/vllm", "vllm-openai", "vllm"],
    "sglang": ["sglang"],
    "mindie": ["mindie"],
    "llama.cpp": ["llama.cpp", "llama-cpp", "llamacpp"],
    "xinference": ["xinference"],
}


def classify_image_engine(
    image_ref: str,
    rules: dict[str, list[str]] | None = None,
) -> str | None:
    """Classify an image reference into a known inference engine by ordered keyword rules."""
    active_rules = rules or DEFAULT_ENGINE_IMAGE_RULES
    lowered = image_ref.lower()
    # Evaluate vllm-ascend before vllm when using dict order
    for engine, keywords in active_rules.items():
        for kw in keywords:
            if kw.lower() in lowered:
                return engine
    return None


def _parse_ports(ports_str: str) -> list[int]:
    found: set[int] = set()
    for m in _HOST_PORT_RE.finditer(ports_str):
        try:
            found.add(int(m.group(1)))
        except ValueError:
            pass
    return sorted(found)


async def probe_docker(
    executor: HostExecutor,
    engine_rules: dict[str, list[str]] | None = None,
    manual_tags: dict[str, str] | None = None,
) -> DockerEnvironmentInfo:
    """Probe Docker daemon, runtimes, images, and existing containers on a host."""
    which_res = await executor.run("command -v docker")
    if not which_res.ok or not which_res.stdout.strip():
        return DockerEnvironmentInfo(installed=False, daemon_running=False, error="docker CLI not found")

    info_res = await executor.run(
        "docker info --format '{{json .}}'",
        use_docker_privilege=True,
    )
    if not info_res.ok:
        return DockerEnvironmentInfo(
            installed=True,
            daemon_running=False,
            error=info_res.stderr.strip() or info_res.stdout.strip() or "docker info failed",
        )

    try:
        info_json = json.loads(info_res.stdout.strip())
    except json.JSONDecodeError:
        info_json = {}

    server_os = str(info_json.get("OSType") or "linux").lower()
    raw_arch = str(info_json.get("Architecture") or "x86_64")
    norm_arch = normalize_oci_arch(raw_arch)
    runtimes_dict = info_json.get("Runtimes") or {}
    runtimes = list(runtimes_dict.keys()) if isinstance(runtimes_dict, dict) else []
    version = str(info_json.get("ServerVersion") or "")

    # Probe images
    imgs_res = await executor.run(
        "docker images --no-trunc --format '{{json .}}'",
        use_docker_privilege=True,
    )
    images: list[DockerImageInfo] = []
    manual_map = manual_tags or {}
    if imgs_res.ok:
        for line in imgs_res.stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            repo = str(item.get("Repository") or "<none>")
            tag = str(item.get("Tag") or "<none>")
            img_id = str(item.get("ID") or "")
            if repo == "<none>" and tag == "<none>":
                full_ref = img_id
            elif tag == "<none>":
                full_ref = repo
            else:
                full_ref = f"{repo}:{tag}"
            images.append(
                DockerImageInfo(
                    repository=repo,
                    tag=tag,
                    image_id=img_id,
                    full_ref=full_ref,
                    size=str(item.get("Size") or ""),
                    created=str(item.get("CreatedSince") or item.get("CreatedAt") or ""),
                    detected_engine=classify_image_engine(full_ref, engine_rules),
                    manual_engine=manual_map.get(full_ref),
                )
            )

    # Probe running/existing containers for port/device occupancy preflight
    ps_res = await executor.run(
        "docker ps -a --no-trunc --format '{{json .}}'",
        use_docker_privilege=True,
    )
    containers: list[ExistingContainerOccupancy] = []
    if ps_res.ok:
        for line in ps_res.stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                c = json.loads(line)
            except json.JSONDecodeError:
                continue
            labels = str(c.get("Labels") or "")
            containers.append(
                ExistingContainerOccupancy(
                    container_id=str(c.get("ID") or ""),
                    name=str(c.get("Names") or ""),
                    image=str(c.get("Image") or ""),
                    status=str(c.get("Status") or ""),
                    ports=_parse_ports(str(c.get("Ports") or "")),
                    managed_by_xpu_pilot=("xpu-pilot.managed=true" in labels),
                )
            )

    return DockerEnvironmentInfo(
        installed=True,
        daemon_running=True,
        version=version,
        server_os=server_os,
        server_arch=raw_arch,
        oci_platform=f"{server_os}/{norm_arch}",
        runtimes=runtimes,
        images=images,
        running_containers=containers,
    )


async def probe_host(
    executor: HostExecutor,
    extra_check_dirs: list[str] | None = None,
    engine_rules: dict[str, list[str]] | None = None,
    manual_tags: dict[str, str] | None = None,
) -> HostProbeSnapshot:
    """Run full system, Docker, and XPU probes for a host."""
    sys_info = await probe_system(executor, extra_check_dirs=extra_check_dirs)
    docker_info = await probe_docker(executor, engine_rules=engine_rules, manual_tags=manual_tags)
    xpus = await detect_all_xpus(executor, docker_info.runtimes)
    return HostProbeSnapshot(
        host_id=executor.host_id,
        system=sys_info,
        xpu_summaries=xpus,
        docker=docker_info,
    )
