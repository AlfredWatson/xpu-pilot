"""Images, local image cache, manual engine tagging, and model weight management routes."""

from __future__ import annotations

import json
import posixpath
from dataclasses import asdict
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from xpu_pilot.models_hub.downloader import HubDownloader
from xpu_pilot.models_hub.scanner import scan_host_model_weights
from xpu_pilot.services.context import AppContext
from xpu_pilot.tasks.engine import TaskContext

router = APIRouter(prefix="/api/assets", tags=["assets"])


def _ctx(request: Request) -> AppContext:
    return request.app.state.ctx


class TagImageRequest(BaseModel):
    host_id: str
    image_ref: str
    engine: str | None = None


class DownloadModelRequest(BaseModel):
    hub: str = "modelscope"  # modelscope | huggingface
    repo_id: str
    dir_name: str
    host_id: str = "local"


class SyncModelRequest(BaseModel):
    dir_name: str
    target_host_id: str


@router.post("/images/tag")
async def tag_image_engine(body: TagImageRequest, request: Request) -> dict:
    ctx = _ctx(request)
    await ctx.hosts.set_image_engine_tag(body.host_id, body.image_ref, body.engine)
    return {"ok": True}


@router.get("/images/cache")
async def list_cached_image_archives(request: Request) -> list[dict]:
    cache_dir = _ctx(request).paths.images_cache_dir
    items: list[dict] = []
    if cache_dir.is_dir():
        for p in sorted(cache_dir.glob("*.tar.gz")):
            st = p.stat()
            items.append({"filename": p.name, "path": str(p), "size_bytes": st.st_size})
    return items


@router.delete("/images/cache/{filename}")
async def delete_cached_image_archive(filename: str, request: Request) -> dict:
    cache_dir = _ctx(request).paths.images_cache_dir
    target = (cache_dir / filename).resolve()
    if target.parent != cache_dir.resolve() or not target.is_file():
        raise HTTPException(status_code=404, detail="Cached archive not found")
    target.unlink()
    return {"deleted": filename}


@router.get("/models/{host_id}")
async def scan_host_models(host_id: str, request: Request) -> list[dict]:
    ctx = _ctx(request)
    try:
        host_row = await ctx.hosts.get_host(host_id)
        executor = await ctx.hosts.get_executor(host_row.id)
        roots = json.loads(host_row.model_root_dirs_json or "[]")
        items = await scan_host_model_weights(executor, roots)
        return [asdict(i) for i in items]
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/models-cache/local")
async def list_local_cached_models(request: Request) -> list[dict]:
    ctx = _ctx(request)
    cache_dir = ctx.paths.models_cache_dir
    if not cache_dir.is_dir():
        return []
    out: list[dict] = []
    for entry in sorted(cache_dir.iterdir()):
        if entry.is_dir():
            total = sum(f.stat().st_size for f in entry.rglob("*") if f.is_file())
            out.append({"name": entry.name, "path": str(entry), "size_bytes": total})
    return out


@router.post("/models/download")
async def download_model_weights(body: DownloadModelRequest, request: Request) -> dict:
    ctx = _ctx(request)
    settings = ctx.settings_mgr.load()
    downloader = HubDownloader(
        proxy_url=settings.proxy_url,
        hf_endpoint=settings.hf_endpoint,
        hf_token=ctx.settings_mgr.get_decrypted_hf_token(settings),
        modelscope_endpoint=settings.modelscope_endpoint,
        modelscope_token=ctx.settings_mgr.get_decrypted_ms_token(settings),
    )
    dest = ctx.paths.models_cache_dir / body.dir_name

    async def _dl(tctx: TaskContext) -> dict:
        def _cb(done: int, total: int, speed: float, msg: str) -> None:
            import asyncio

            if total > 0:
                pct = (done / total) * 100.0
                asyncio.get_running_loop().create_task(
                    tctx.report(stage="downloading_weights", progress_pct=pct, speed_bps=speed, message=msg)
                )

        if body.hub == "huggingface":
            await downloader.download_huggingface(body.repo_id, dest, progress_cb=_cb)
        else:
            await downloader.download_modelscope(
                body.repo_id, dest, progress_cb=_cb, cancel_event=tctx.cancel_event
            )
        return {"path": str(dest)}

    task_id = await ctx.task_engine.submit(
        task_type="download_weights",
        title=f"Download {body.repo_id} ({body.hub})",
        host_id=body.host_id,
        coro_fn=_dl,
    )
    return {"task_id": task_id}


@router.post("/models/sync")
async def sync_model_to_host(body: SyncModelRequest, request: Request) -> dict:
    ctx = _ctx(request)
    local_dir: Path = ctx.paths.models_cache_dir / body.dir_name
    if not local_dir.is_dir():
        raise HTTPException(status_code=404, detail=f"Local model cache not found: {local_dir}")

    host_row = await ctx.hosts.get_host(body.target_host_id)
    roots = json.loads(host_row.model_root_dirs_json or "[]")
    if not roots:
        raise HTTPException(status_code=400, detail="Target host has no model_root_dirs configured")
    remote_dir = posixpath.join(roots[0].rstrip("/"), body.dir_name)

    async def _sync(tctx: TaskContext) -> dict:
        import asyncio

        executor = await ctx.hosts.get_executor(host_row.id)
        loop = asyncio.get_running_loop()

        def _cb(done: int, total: int, speed: float) -> None:
            if total > 0:
                loop.create_task(
                    tctx.report(
                        stage="syncing_weights",
                        progress_pct=(done / total) * 100.0,
                        speed_bps=speed,
                        message=f"Syncing {body.dir_name} to {host_row.name}",
                    )
                )

        await executor.sync_dir_resumable(
            local_dir, remote_dir, progress_cb=_cb, cancel_event=tctx.cancel_event
        )
        return {"remote_dir": remote_dir}

    task_id = await ctx.task_engine.submit(
        task_type="sync_weights",
        title=f"Sync {body.dir_name} -> {host_row.name}",
        host_id=host_row.id,
        coro_fn=_sync,
    )
    return {"task_id": task_id}
