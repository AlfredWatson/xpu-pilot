"""Unit tests for bidirectional YAML config management and Docker command rendering."""

from __future__ import annotations

from pathlib import Path

from xpu_pilot.configs.manager import ModelConfigManager
from xpu_pilot.configs.renderer import DockerCommandRenderer
from xpu_pilot.probe.schemas import (
    DockerEnvironmentInfo,
    HostProbeSnapshot,
    SystemInfo,
    XPUVendorSummary,
)

SAMPLE_YAML = """# Top-level model comment
model_id: qwen2.5-32b-instruct
display_name: Qwen2.5-32B-Instruct
source:
  modelscope_repo: Qwen/Qwen2.5-32B-Instruct
  huggingface_repo: Qwen/Qwen2.5-32B-Instruct
  default_dir_name: Qwen2.5-32B-Instruct

platforms:
  linux-nvidia:
    defaults:
      engine: vllm
      image: vllm/vllm-openai:v0.7.3
      container_model_path: /models/Qwen2.5-32B-Instruct
      shm_size: 16g
      env:
        VLLM_LOGGING_LEVEL: INFO
    profiles:
      tp2-standard:
        # Keep this profile comment
        description: Dual GPU standard profile
        device_ids: [0, 1]
        host_port: 8000
        container_port: 8000
        serve_args:
          - --model=/models/Qwen2.5-32B-Instruct
          - --tensor-parallel-size=2
        extra_docker_args:
          - --ipc=host

  linux-ascend:
    defaults:
      engine: vllm-ascend
      image: quay.io/ascend/vllm-ascend:v0.7.3-openeuler
      container_model_path: /models/Qwen2.5-32B-Instruct
      shm_size: 32g
    profiles:
      ascend-910b-tp4:
        description: Ascend 910B 4-card profile
        device_ids: [0, 1, 2, 3]
        host_port: 8000
        container_port: 8000
        serve_args:
          - vllm
          - serve
          - /models/Qwen2.5-32B-Instruct
"""


def test_yaml_bidirectional_preserves_comments(tmp_path: Path) -> None:
    mgr = ModelConfigManager(tmp_path / "models")
    cfg = mgr.save_raw_yaml("qwen2.5-32b-instruct", SAMPLE_YAML)
    assert cfg.display_name == "Qwen2.5-32B-Instruct"

    cfg.platforms["linux-nvidia"].profiles["tp2-standard"].host_port = 8010
    saved_path = mgr.save(cfg)

    raw_after = saved_path.read_text(encoding="utf-8")
    assert "# Top-level model comment" in raw_after
    assert "# Keep this profile comment" in raw_after
    assert "host_port: 8010" in raw_after


def test_render_nvidia_and_ascend_commands(tmp_path: Path) -> None:
    mgr = ModelConfigManager(tmp_path / "models")
    mgr.save_raw_yaml("qwen2.5-32b-instruct", SAMPLE_YAML)

    nv_spec = mgr.resolve_profile(
        "qwen2.5-32b-instruct",
        "linux-nvidia",
        "tp2-standard",
        override_device_ids=[2, 3],
        override_host_port=8090,
    )
    nv_cmd = DockerCommandRenderer.build_args(
        nv_spec,
        instance_id="inst-1",
        container_name="xpu-qwen-tp2",
        host_model_dir="/data/models/Qwen2.5-32B-Instruct",
    )
    assert "--gpus" in nv_cmd and "device=2,3" in nv_cmd
    assert "8090:8000" in nv_cmd
    assert "--ipc=host" in nv_cmd
    assert "xpu-pilot.managed=true" in nv_cmd

    asc_spec = mgr.resolve_profile("qwen2.5-32b-instruct", "linux-ascend", "ascend-910b-tp4")

    # Case 1: Ascend without ascend-docker-runtime -> explicit /dev/davinci* & driver mounts
    snap_no_rt = HostProbeSnapshot(
        host_id="h1",
        system=SystemInfo(os_family="kylin", distro_name="Kylin V10", arch="aarch64", oci_platform="linux/arm64"),
        xpu_summaries=[XPUVendorSummary(vendor="ascend", available=True, runtime_ready=False)],
        docker=DockerEnvironmentInfo(installed=True, daemon_running=True),
    )
    asc_cmd_raw = DockerCommandRenderer.build_args(
        asc_spec,
        instance_id="inst-2",
        container_name="xpu-qwen-ascend",
        host_snapshot=snap_no_rt,
    )
    assert "/dev/davinci0" in asc_cmd_raw
    assert "/dev/davinci3" in asc_cmd_raw
    assert "/dev/davinci_manager" in asc_cmd_raw
    assert "/usr/local/Ascend/driver:/usr/local/Ascend/driver:ro" in asc_cmd_raw

    # Case 2: Ascend with ascend-docker-runtime -> --runtime=ascend & ASCEND_VISIBLE_DEVICES
    snap_rt = HostProbeSnapshot(
        host_id="h2",
        system=SystemInfo(os_family="kylin", distro_name="Kylin V10", arch="aarch64", oci_platform="linux/arm64"),
        xpu_summaries=[XPUVendorSummary(vendor="ascend", available=True, runtime_ready=True)],
        docker=DockerEnvironmentInfo(installed=True, daemon_running=True, runtimes=["runc", "ascend"]),
    )
    asc_cmd_rt = DockerCommandRenderer.build_args(
        asc_spec,
        instance_id="inst-3",
        container_name="xpu-qwen-ascend-rt",
        host_snapshot=snap_rt,
    )
    assert "--runtime=ascend" in asc_cmd_rt
    assert "ASCEND_VISIBLE_DEVICES=0,1,2,3" in asc_cmd_rt
