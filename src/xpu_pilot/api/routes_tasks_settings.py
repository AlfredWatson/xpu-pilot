"""Async task monitoring, WebSocket event broadcast, and global settings routes."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from xpu_pilot.api.ws_utils import run_until_ws_disconnect
from xpu_pilot.configs.global_settings import RegistryAuthConfig
from xpu_pilot.services.context import AppContext

router = APIRouter(prefix="/api", tags=["tasks-settings"])


def _ctx(request: Request) -> AppContext:
    return request.app.state.ctx


@router.get("/tasks")
async def list_tasks(request: Request, limit: int = 50) -> list[dict]:
    return await _ctx(request).task_engine.list_tasks(limit=limit)


@router.get("/tasks/{task_id}")
async def get_task(task_id: str, request: Request) -> dict:
    t = await _ctx(request).task_engine.get_task(task_id)
    if not t:
        raise HTTPException(status_code=404, detail="Task not found")
    return t


@router.get("/tasks/{task_id}/log")
async def get_task_log(task_id: str, request: Request) -> dict:
    t = await _ctx(request).task_engine.get_task(task_id)
    if not t or not t.get("log_file"):
        raise HTTPException(status_code=404, detail="Task log not found")
    p = Path(t["log_file"])
    return {"content": p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""}


@router.post("/tasks/{task_id}/cancel")
async def cancel_task(task_id: str, request: Request) -> dict:
    ok = await _ctx(request).task_engine.cancel(task_id)
    return {"cancelled": ok}


@router.websocket("/ws/events")
async def ws_events(websocket: WebSocket) -> None:
    await websocket.accept()
    ctx: AppContext = websocket.app.state.ctx
    q = ctx.task_engine.subscribe()

    async def _pump_events() -> None:
        while True:
            ev = await q.get()
            await websocket.send_json(ev)

    try:
        await run_until_ws_disconnect(websocket, _pump_events())
    except WebSocketDisconnect:
        pass
    finally:
        ctx.task_engine.unsubscribe(q)


class UpdateSettingsRequest(BaseModel):
    resources_dir: str | None = None
    default_remote_image_upload_dir: str | None = None
    remote_cleanup_image_archive: bool | None = None
    local_cleanup_image_archive: bool | None = None
    default_model_root_dirs: list[str] | None = None
    proxy_url: str | None = None
    registry_mirrors: dict[str, str] | None = None
    hf_endpoint: str | None = None
    hf_token: str | None = None
    modelscope_endpoint: str | None = None
    modelscope_token: str | None = None
    monitor_fast_interval_sec: float | None = None
    monitor_medium_interval_sec: float | None = None
    monitor_slow_interval_sec: float | None = None
    new_registry_auth: dict | None = None


@router.get("/settings")
async def get_settings(request: Request) -> dict:
    s = _ctx(request).settings_mgr.load()
    data = s.model_dump(mode="json")
    # Mask encrypted secrets in API response
    data["has_hf_token"] = bool(s.hf_token_encrypted)
    data["has_modelscope_token"] = bool(s.modelscope_token_encrypted)
    data["has_web_access_token"] = bool(s.web_access_token_encrypted)
    data.pop("hf_token_encrypted", None)
    data.pop("modelscope_token_encrypted", None)
    data.pop("web_access_token_encrypted", None)
    for auth in data.get("registry_auths", []):
        auth["has_password"] = bool(auth.pop("password_encrypted", None))
    return data


@router.patch("/settings")
async def update_settings(body: UpdateSettingsRequest, request: Request) -> dict:
    ctx = _ctx(request)
    s = ctx.settings_mgr.load()
    if body.resources_dir is not None:
        s.resources_dir = body.resources_dir
    if body.default_remote_image_upload_dir is not None:
        s.default_remote_image_upload_dir = body.default_remote_image_upload_dir
    if body.remote_cleanup_image_archive is not None:
        s.remote_cleanup_image_archive = body.remote_cleanup_image_archive
    if body.local_cleanup_image_archive is not None:
        s.local_cleanup_image_archive = body.local_cleanup_image_archive
    if body.default_model_root_dirs is not None:
        s.default_model_root_dirs = body.default_model_root_dirs
    if body.proxy_url is not None:
        s.proxy_url = body.proxy_url or None
    if body.registry_mirrors is not None:
        s.registry_mirrors = body.registry_mirrors
    if body.hf_endpoint is not None:
        s.hf_endpoint = body.hf_endpoint
    if body.hf_token:
        s.hf_token_encrypted = ctx.secret_box.encrypt(body.hf_token)
    if body.modelscope_endpoint is not None:
        s.modelscope_endpoint = body.modelscope_endpoint
    if body.modelscope_token:
        s.modelscope_token_encrypted = ctx.secret_box.encrypt(body.modelscope_token)
    if body.monitor_fast_interval_sec is not None:
        s.monitor_fast_interval_sec = max(1.0, float(body.monitor_fast_interval_sec))
    if body.monitor_medium_interval_sec is not None:
        s.monitor_medium_interval_sec = max(3.0, float(body.monitor_medium_interval_sec))
    if body.monitor_slow_interval_sec is not None:
        s.monitor_slow_interval_sec = max(15.0, float(body.monitor_slow_interval_sec))
    if body.new_registry_auth:
        reg = body.new_registry_auth["registry"]
        s.registry_auths = [a for a in s.registry_auths if a.registry != reg]
        s.registry_auths.append(
            RegistryAuthConfig(
                registry=reg,
                username=body.new_registry_auth["username"],
                password_encrypted=ctx.secret_box.encrypt(body.new_registry_auth.get("password")),
                insecure=bool(body.new_registry_auth.get("insecure", False)),
            )
        )
    ctx.settings_mgr.save(s)
    return await get_settings(request)
