"""Image preparation pipeline with remote pull -> local arch cache -> upload -> load -> cleanup."""

from __future__ import annotations

import asyncio
import posixpath
import shlex
from dataclasses import dataclass
from pathlib import Path

from xpu_pilot.executors.base import HostExecutor
from xpu_pilot.oci.puller import (
    OCIRegistryPuller,
    cache_archive_path,
    export_local_docker_image_if_matches,
)
from xpu_pilot.tasks.engine import TaskContext


@dataclass
class ImagePreparePolicy:
    target_platform: str  # e.g. linux/arm64 or linux/amd64
    images_cache_dir: Path
    remote_upload_dir: str
    remote_cleanup_archive: bool = True
    local_cleanup_archive: bool = False
    offline_mode: bool = False


async def ensure_image_on_host(
    executor: HostExecutor,
    image_ref: str,
    policy: ImagePreparePolicy,
    puller: OCIRegistryPuller,
    ctx: TaskContext | None = None,
) -> dict[str, str]:
    """Ensure image_ref is present on the target host, falling back to local cross-arch pull + SFTP load."""

    async def _log(stage: str, pct: float, msg: str, speed: float | None = None) -> None:
        if ctx:
            await ctx.report(stage=stage, progress_pct=pct, speed_bps=speed, message=msg)

    # 1. Check if image already exists on target host
    insp = await executor.run(
        f"docker image inspect {shlex.quote(image_ref)} >/dev/null 2>&1 && echo PRESENT",
        use_docker_privilege=True,
    )
    if insp.ok and "PRESENT" in insp.stdout:
        await _log("image_ready", 100.0, f"Image {image_ref} already present on {executor.host_id}")
        return {"source": "host_existing", "image": image_ref}

    # Local host: simply docker pull
    if executor.is_local:
        await _log("local_pull", 10.0, f"Pulling {image_ref} on local Docker daemon...")
        pull_res = await executor.run(
            f"docker pull {shlex.quote(image_ref)}",
            timeout=1800.0,
            use_docker_privilege=True,
        )
        pull_res.raise_for_error(f"Local docker pull failed for {image_ref}")
        await _log("image_ready", 100.0, f"Pulled {image_ref} locally")
        return {"source": "local_docker_pull", "image": image_ref}

    # 2. Remote host: try remote docker pull first unless offline_mode is enabled
    if not policy.offline_mode:
        await _log("remote_pull", 5.0, f"Trying remote docker pull {image_ref} on {executor.host_id}...")
        pull_res = await executor.run(
            f"docker pull {shlex.quote(image_ref)}",
            timeout=600.0,
            use_docker_privilege=True,
        )
        if pull_res.ok:
            await _log("image_ready", 100.0, f"Remote docker pull succeeded for {image_ref}")
            return {"source": "remote_docker_pull", "image": image_ref}
        await _log(
            "fallback_local_pull",
            10.0,
            f"Remote pull failed ({pull_res.stderr.strip() or 'network error'}); falling back to local cache/pull for {policy.target_platform}",
        )
    else:
        await _log(
            "fallback_local_pull",
            10.0,
            f"Host is in offline mode; preparing {image_ref} ({policy.target_platform}) locally",
        )

    # 3. Check local ./resources/images cache for matching image + tag + os/arch
    archive_path = cache_archive_path(policy.images_cache_dir, image_ref, policy.target_platform)
    loop = asyncio.get_running_loop()
    cancel_ev = ctx.cancel_event if ctx else None

    if archive_path.is_file():
        await _log("cache_hit", 45.0, f"Using cached archive {archive_path.name}")
    else:
        def _oci_progress(done: int, total: int, speed: float, msg: str) -> None:
            if ctx and total > 0:
                pct = 10.0 + (done / total) * 35.0
                loop.create_task(ctx.report(stage="local_oci_pull", progress_pct=pct, speed_bps=speed, message=msg))

        try:
            await puller.pull_to_archive(
                image_ref=image_ref,
                target_platform=policy.target_platform,
                dest_archive=archive_path,
                progress_cb=_oci_progress,
                cancel_event=cancel_ev,
            )
        except Exception as oci_exc:
            # Fallback to local docker save if unpushed local image matches target_platform
            exported = await export_local_docker_image_if_matches(
                image_ref=image_ref,
                target_platform=policy.target_platform,
                dest_archive=archive_path,
            )
            if not exported:
                raise RuntimeError(
                    f"Failed to pull {image_ref} ({policy.target_platform}) via OCI registry "
                    f"and no matching local Docker image exists: {oci_exc}"
                ) from oci_exc

    archive_size = archive_path.stat().st_size

    # 4. Pre-flight check remote disk space in configured upload directory (require 2.1x for tar + load)
    free_bytes = await executor.disk_free_bytes(policy.remote_upload_dir)
    required_bytes = int(archive_size * 2.1)
    if free_bytes < required_bytes:
        raise RuntimeError(
            f"Insufficient remote disk space in '{policy.remote_upload_dir}': "
            f"free={free_bytes / (1024**3):.2f} GB, required~={required_bytes / (1024**3):.2f} GB"
        )

    # 5. Resumable SFTP upload to remote_upload_dir
    remote_archive = posixpath.join(policy.remote_upload_dir.rstrip("/"), archive_path.name)
    await _log("uploading_image", 48.0, f"Uploading {archive_path.name} to {executor.host_id}:{remote_archive}")

    def _upload_progress(sent: int, total: int, speed: float) -> None:
        if ctx and total > 0:
            pct = 48.0 + (sent / total) * 37.0
            eta = (total - sent) / speed if speed > 0 else None
            loop.create_task(
                ctx.report(
                    stage="uploading_image",
                    progress_pct=pct,
                    speed_bps=speed,
                    eta_seconds=eta,
                    message=f"Uploading {archive_path.name} ({sent / (1024**2):.1f}/{total / (1024**2):.1f} MB)",
                )
            )

    await executor.upload_file_resumable(
        local_path=archive_path,
        remote_path=remote_archive,
        progress_cb=_upload_progress,
        cancel_event=cancel_ev,
    )

    # 6. Remote docker load
    await _log("docker_load", 88.0, f"Running docker load on {executor.host_id}...")
    load_res = await executor.run(
        f"docker load -i {shlex.quote(remote_archive)}",
        timeout=1800.0,
        use_docker_privilege=True,
    )
    load_res.raise_for_error(f"Remote docker load failed for {remote_archive}")

    # 7. Configurable cleanup on remote and local
    if policy.remote_cleanup_archive:
        await executor.run(f"rm -f {shlex.quote(remote_archive)}")
        await _log("cleanup", 96.0, f"Removed remote archive {remote_archive}")

    if policy.local_cleanup_archive and archive_path.exists():
        archive_path.unlink()
        await _log("cleanup", 98.0, f"Removed local archive {archive_path}")

    await _log("image_ready", 100.0, f"Image {image_ref} loaded and ready on {executor.host_id}")
    return {"source": "local_fallback_upload", "image": image_ref, "archive": str(archive_path)}
