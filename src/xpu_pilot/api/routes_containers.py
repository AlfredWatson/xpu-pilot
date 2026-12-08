"""Container lifecycle, live log streaming, log archive export, and SSH tunnel routes."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from pydantic import BaseModel

from xpu_pilot.api.ws_utils import run_until_ws_disconnect
from xpu_pilot.services.context import AppContext

router = APIRouter(prefix="/api/containers", tags=["containers"])


def _ctx(request: Request) -> AppContext:
    return request.app.state.ctx


class LaunchRequest(BaseModel):
    host_id: str
    model_id: str
    platform_key: str
    profile_name: str
    override_device_ids: list[int] | None = None
    override_host_port: int | None = None
    auto_prepare_weights: bool = True
    preferred_hub: str = "modelscope"


class OpenTunnelRequest(BaseModel):
    local_port: int = 0


@router.get("")
async def list_containers(request: Request, host_id: str | None = None, reconcile: bool = True) -> list[dict]:
    return await _ctx(request).containers.list_instances(host_id=host_id, reconcile=reconcile)


@router.post("/launch")
async def launch_container(body: LaunchRequest, request: Request) -> dict:
    try:
        task_id = await _ctx(request).containers.launch_async(**body.model_dump())
        return {"task_id": task_id}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{instance_id}/stop")
async def stop_container(instance_id: str, request: Request) -> dict:
    try:
        return await _ctx(request).containers.stop_container(instance_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{instance_id}/start")
async def start_container(instance_id: str, request: Request) -> dict:
    try:
        return await _ctx(request).containers.start_container(instance_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{instance_id}/restart")
async def restart_container(instance_id: str, request: Request) -> dict:
    try:
        return await _ctx(request).containers.restart_container(instance_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/{instance_id}")
async def delete_container(instance_id: str, request: Request) -> dict:
    try:
        return await _ctx(request).containers.delete_container(instance_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{instance_id}/logs/export")
async def export_logs(instance_id: str, request: Request) -> FileResponse:
    try:
        path = await _ctx(request).containers.export_container_logs(instance_id)
        return FileResponse(path=str(path), filename=path.name, media_type="text/plain")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.websocket("/ws/{instance_id}/logs")
async def ws_container_logs(websocket: WebSocket, instance_id: str, tail: int = 200) -> None:
    await websocket.accept()
    ctx: AppContext = websocket.app.state.ctx

    async def _stream() -> None:
        async for line in ctx.containers.stream_logs(instance_id, tail=tail, follow=True):
            await websocket.send_text(line)

    try:
        await run_until_ws_disconnect(websocket, _stream())
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        try:
            await websocket.send_text(f"[xpu-pilot] log stream ended: {exc}")
        except Exception:
            pass


@router.get("/tunnels/all")
async def list_tunnels(request: Request) -> list[dict]:
    return _ctx(request).tunnels.list_tunnels()


@router.post("/{instance_id}/tunnel")
async def open_tunnel(instance_id: str, body: OpenTunnelRequest, request: Request) -> dict:
    ctx = _ctx(request)
    try:
        row = await ctx.containers.get_instance(instance_id)
        if not row.host_port:
            raise ValueError("Instance has no host_port to forward")
        return await ctx.tunnels.open_tunnel(
            instance_id=row.id,
            host_id=row.host_id,
            remote_port=row.host_port,
            local_port=body.local_port,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/tunnels/{tunnel_id}")
async def close_tunnel(tunnel_id: str, request: Request) -> dict:
    await _ctx(request).tunnels.close_tunnel(tunnel_id)
    return {"closed": tunnel_id}
