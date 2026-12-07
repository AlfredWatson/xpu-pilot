"""Model weight preparation pipeline: scan remote -> remote pull -> local fallback -> incremental sync."""

from __future__ import annotations

import asyncio
import posixpath
import shlex
from pathlib import Path

from xpu_pilot.configs.model_schema import ModelSourceSpec
from xpu_pilot.executors.base import HostExecutor
from xpu_pilot.models_hub.downloader import HubDownloader
from xpu_pilot.models_hub.scanner import scan_host_model_weights
from xpu_pilot.tasks.engine import TaskContext


async def ensure_model_weights_on_host(
    executor: HostExecutor,
    source: ModelSourceSpec,
    *,
    model_root_dirs: list[str],
    local_models_cache_dir: Path,
    downloader: HubDownloader,
    preferred_hub: str = "modelscope",
    offline_mode: bool = False,
    ctx: TaskContext | None = None,
) -> str:
    """Ensure model weights exist on target host, returning the resolved host directory path."""

    async def _log(stage: str, pct: float, msg: str, speed: float | None = None) -> None:
        if ctx:
            await ctx.report(stage=stage, progress_pct=pct, speed_bps=speed, message=msg)

    # 1. Scan existing directories on target host
    existing = await scan_host_model_weights(executor, model_root_dirs)
    for item in existing:
        if item.name == source.default_dir_name:
            await _log("weights_ready", 100.0, f"Found model weights at {item.full_path}")
            return item.full_path

    if not model_root_dirs:
        raise RuntimeError("No model_root_dirs configured on target host")

    target_root = model_root_dirs[0]
    remote_model_dir = posixpath.join(target_root.rstrip("/"), source.default_dir_name)
    local_model_dir = local_models_cache_dir / source.default_dir_name

    # 2. Local host: download directly into target_root
    if executor.is_local:
        dest = Path(remote_model_dir).expanduser()
        await _download_from_hub(downloader, source, dest, preferred_hub, ctx)
        await _log("weights_ready", 100.0, f"Model weights ready at {dest}")
        return str(dest)

    # 3. Remote host: try remote hub pull if not offline_mode
    if not offline_mode:
        await _log("remote_weights_pull", 10.0, f"Attempting remote pull of {source.default_dir_name} on {executor.host_id}...")
        remote_ok = await _try_remote_hub_pull(executor, source, remote_model_dir, preferred_hub)
        if remote_ok:
            await _log("weights_ready", 100.0, f"Remote pull succeeded at {remote_model_dir}")
            return remote_model_dir
        await _log(
            "weights_fallback_local",
            15.0,
            "Remote weight pull unavailable/failed; downloading locally to ./resources/models/ for sync",
        )

    # 4. Ensure weights in local cache ./resources/models/
    if not (local_model_dir.is_dir() and any(local_model_dir.iterdir())):
        await _download_from_hub(downloader, source, local_model_dir, preferred_hub, ctx)

    # 5. Incremental resumable sync to remote_model_dir
    loop = asyncio.get_running_loop()
    cancel_ev = ctx.cancel_event if ctx else None

    def _sync_cb(done: int, total: int, speed: float) -> None:
        if ctx and total > 0:
            pct = 50.0 + (done / total) * 48.0
            loop.create_task(
                ctx.report(
                    stage="syncing_weights",
                    progress_pct=pct,
                    speed_bps=speed,
                    message=f"Syncing weights ({done / (1024**3):.2f}/{total / (1024**3):.2f} GB)",
                )
            )

    await executor.sync_dir_resumable(
        local_dir=local_model_dir,
        remote_dir=remote_model_dir,
        progress_cb=_sync_cb,
        cancel_event=cancel_ev,
    )
    await _log("weights_ready", 100.0, f"Weights synced to {remote_model_dir}")
    return remote_model_dir


async def _download_from_hub(
    downloader: HubDownloader,
    source: ModelSourceSpec,
    dest_dir: Path,
    preferred_hub: str,
    ctx: TaskContext | None,
) -> None:
    loop = asyncio.get_running_loop()
    cancel_ev = ctx.cancel_event if ctx else None

    def _dl_cb(done: int, total: int, speed: float, msg: str) -> None:
        if ctx and total > 0:
            pct = 15.0 + (done / total) * 35.0
            loop.create_task(ctx.report(stage="downloading_weights", progress_pct=pct, speed_bps=speed, message=msg))

    if preferred_hub == "modelscope" and source.modelscope_repo:
        await downloader.download_modelscope(
            source.modelscope_repo,
            dest_dir,
            progress_cb=_dl_cb,
            cancel_event=cancel_ev,
        )
    elif source.huggingface_repo:
        await downloader.download_huggingface(
            source.huggingface_repo,
            dest_dir,
            progress_cb=_dl_cb,
        )
    elif source.modelscope_repo:
        await downloader.download_modelscope(
            source.modelscope_repo,
            dest_dir,
            progress_cb=_dl_cb,
            cancel_event=cancel_ev,
        )
    else:
        raise RuntimeError(f"No modelscope_repo or huggingface_repo configured for {source.default_dir_name}")


async def _try_remote_hub_pull(
    executor: HostExecutor,
    source: ModelSourceSpec,
    remote_model_dir: str,
    preferred_hub: str,
) -> bool:
    if preferred_hub == "modelscope" and source.modelscope_repo:
        cmd = (
            f"mkdir -p {shlex.quote(remote_model_dir)} && "
            f"(modelscope download --model {shlex.quote(source.modelscope_repo)} "
            f"--local_dir {shlex.quote(remote_model_dir)})"
        )
        res = await executor.run(cmd, timeout=1800.0)
        return res.ok
    if source.huggingface_repo:
        cmd = (
            f"mkdir -p {shlex.quote(remote_model_dir)} && "
            f"(huggingface-cli download {shlex.quote(source.huggingface_repo)} "
            f"--local-dir {shlex.quote(remote_model_dir)})"
        )
        res = await executor.run(cmd, timeout=1800.0)
        return res.ok
    return False
