"""Host management, SSH config import, and probe API routes."""

from __future__ import annotations

import asyncio
from dataclasses import asdict
from typing import Any

import anyio
from fastapi import APIRouter, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from xpu_pilot.services.context import AppContext

router = APIRouter(prefix="/api/hosts", tags=["hosts"])


def _ctx(request: Request) -> AppContext:
    return request.app.state.ctx


class AddSSHHostRequest(BaseModel):
    name: str
    ssh_host: str
    ssh_port: int = 22
    ssh_user: str | None = None
    ssh_identity_file: str | None = None
    ssh_proxy_jump: str | None = None
    ssh_password: str | None = None
    ssh_passphrase: str | None = None
    use_sudo_docker: bool = False
    remote_image_upload_dir: str | None = None
    remote_cleanup_image_archive: bool | None = None
    model_root_dirs: list[str] | None = None
    offline_mode: bool = False
    auto_probe: bool = True


class ImportSSHRequest(BaseModel):
    aliases: list[str]


class UpdateHostPolicyRequest(BaseModel):
    remote_image_upload_dir: str | None = None
    remote_cleanup_image_archive: bool | None = None
    model_root_dirs: list[str] | None = None
    offline_mode: bool | None = None
    use_sudo_docker: bool | None = None


@router.get("")
async def list_hosts(request: Request) -> list[dict]:
    return await _ctx(request).hosts.list_hosts()


@router.get("/ssh-config/scan")
async def scan_ssh_config(request: Request) -> list[dict]:
    return [asdict(c) for c in _ctx(request).hosts.scan_ssh_config_candidates()]


@router.post("/ssh-config/import")
async def import_ssh_config(body: ImportSSHRequest, request: Request) -> list[dict]:
    try:
        return await _ctx(request).hosts.import_from_ssh_config(body.aliases)
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("")
async def add_host(body: AddSSHHostRequest, request: Request) -> dict:
    try:
        return await _ctx(request).hosts.add_ssh_host(**body.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{host_id}/probe")
async def probe_host(host_id: str, request: Request) -> dict:
    try:
        snap = await _ctx(request).hosts.probe_and_save(host_id)
        return snap.model_dump(mode="json")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.patch("/{host_id}/policy")
async def update_host_policy(host_id: str, body: UpdateHostPolicyRequest, request: Request) -> dict:
    try:
        return await _ctx(request).hosts.update_host_policy(host_id, **body.model_dump())
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/{host_id}")
async def delete_host(host_id: str, request: Request) -> dict:
    try:
        await _ctx(request).hosts.delete_host(host_id)
        return {"deleted": host_id}
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{host_id}/telemetry")
async def get_host_telemetry(
    host_id: str,
    request: Request,
    tiers: str = Query(default="fast,medium,slow"),
) -> dict:
    tier_list = [t.strip() for t in tiers.split(",") if t.strip()]
    try:
        snap = await _ctx(request).host_monitor.collect_once(host_id, tiers=tier_list)
        return snap.model_dump(mode="json")
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.websocket("/ws/monitor")
async def ws_host_monitor(websocket: WebSocket) -> None:
    await websocket.accept()
    ctx: AppContext = websocket.app.state.ctx
    queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=100)

    async def _send_loop(tg: anyio.abc.TaskGroup) -> None:
        try:
            while True:
                msg = await queue.get()
                await websocket.send_json(msg)
        except (WebSocketDisconnect, RuntimeError):
            tg.cancel_scope.cancel()

    async def _recv_loop(tg: anyio.abc.TaskGroup) -> None:
        try:
            while True:
                data = await websocket.receive_json()
                if not isinstance(data, dict):
                    continue
                action = data.get("action")
                if action == "subscribe":
                    host_ids = [str(h) for h in (data.get("host_ids") or []) if h]
                    await ctx.host_monitor.set_subscriptions(queue, host_ids)
                elif action == "refresh":
                    host_id = str(data.get("host_id") or "")
                    tiers = [str(t) for t in (data.get("tiers") or ["fast", "medium", "slow"])]
                    if host_id:
                        await ctx.host_monitor.refresh_tiers(host_id, tiers)
        except (WebSocketDisconnect, RuntimeError):
            tg.cancel_scope.cancel()

    try:
        async with anyio.create_task_group() as tg:
            tg.start_soon(_send_loop, tg)
            tg.start_soon(_recv_loop, tg)
    except WebSocketDisconnect:
        pass
    finally:
        await ctx.host_monitor.unsubscribe_all(queue)
