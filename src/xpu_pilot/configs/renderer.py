"""Render ResolvedLaunchSpec + HostProbeSnapshot into a complete docker run command."""

from __future__ import annotations

import shlex

from xpu_pilot.configs.model_schema import ResolvedLaunchSpec
from xpu_pilot.probe.schemas import HostProbeSnapshot


class DockerCommandRenderer:
    """Translates high-level model launch profiles into concrete docker run CLI arguments."""

    @staticmethod
    def build_args(
        spec: ResolvedLaunchSpec,
        *,
        instance_id: str,
        container_name: str,
        host_model_dir: str | None = None,
        host_snapshot: HostProbeSnapshot | None = None,
    ) -> list[str]:
        args: list[str] = [
            "docker",
            "run",
            "-d",
            "--name",
            container_name,
            "--label",
            "xpu-pilot.managed=true",
            "--label",
            f"xpu-pilot.instance_id={instance_id}",
            "--label",
            f"xpu-pilot.model={spec.model_id}",
            "--label",
            f"xpu-pilot.platform={spec.platform_key}",
            "--label",
            f"xpu-pilot.profile={spec.profile_name}",
            "--label",
            f"xpu-pilot.engine={spec.engine}",
        ]

        if spec.shm_size:
            args.extend(["--shm-size", spec.shm_size])

        if spec.host_port and spec.container_port:
            args.extend(["-p", f"{spec.host_port}:{spec.container_port}"])

        if host_model_dir and spec.container_model_path:
            args.extend(["-v", f"{host_model_dir}:{spec.container_model_path}:ro"])

        for vol in spec.volumes:
            args.extend(["-v", vol])

        # XPU device & runtime translation
        env_map = dict(spec.env)
        platform_lower = spec.platform_key.lower()
        engine_lower = spec.engine.lower()
        is_ascend = "ascend" in platform_lower or "ascend" in engine_lower or "mindie" in engine_lower
        is_nvidia = "nvidia" in platform_lower or "cuda" in platform_lower

        if is_ascend and spec.device_ids:
            ascend_runtime_ready = False
            if host_snapshot:
                for xpu in host_snapshot.xpu_summaries:
                    if xpu.vendor == "ascend" and xpu.runtime_ready:
                        ascend_runtime_ready = True
                        break
            dev_csv = ",".join(str(i) for i in spec.device_ids)
            if ascend_runtime_ready:
                args.extend(["--runtime=ascend"])
                env_map.setdefault("ASCEND_VISIBLE_DEVICES", dev_csv)
            else:
                for dev_id in spec.device_ids:
                    args.extend(["--device", f"/dev/davinci{dev_id}"])
                for ctrl_dev in ("/dev/davinci_manager", "/dev/devmm_svm", "/dev/hisi_hdc"):
                    args.extend(["--device", ctrl_dev])
                args.extend(["-v", "/usr/local/Ascend/driver:/usr/local/Ascend/driver:ro"])
                args.extend(["-v", "/usr/local/sbin/npu-smi:/usr/local/sbin/npu-smi:ro"])
        elif (is_nvidia or (not is_ascend and spec.device_ids)) and spec.device_ids:
            dev_csv = ",".join(str(i) for i in spec.device_ids)
            args.extend(["--gpus", f"device={dev_csv}"])

        for k, v in env_map.items():
            args.extend(["-e", f"{k}={v}"])

        args.extend(spec.extra_docker_args)
        args.append(spec.image)

        if spec.command_override is not None:
            args.extend(spec.command_override)
        else:
            args.extend(spec.serve_args)

        return args

    @classmethod
    def build_shell_command(
        cls,
        spec: ResolvedLaunchSpec,
        *,
        instance_id: str,
        container_name: str,
        host_model_dir: str | None = None,
        host_snapshot: HostProbeSnapshot | None = None,
    ) -> str:
        args = cls.build_args(
            spec,
            instance_id=instance_id,
            container_name=container_name,
            host_model_dir=host_model_dir,
            host_snapshot=host_snapshot,
        )
        return shlex.join(args)
