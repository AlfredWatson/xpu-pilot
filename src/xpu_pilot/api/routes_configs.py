"""Model YAML launch configuration CRUD, preview rendering, and preflight check routes."""

from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from xpu_pilot.configs.model_schema import ModelConfigFile
from xpu_pilot.configs.renderer import DockerCommandRenderer
from xpu_pilot.probe.schemas import HostProbeSnapshot
from xpu_pilot.services.context import AppContext

router = APIRouter(prefix="/api/configs", tags=["configs"])


def _ctx(request: Request) -> AppContext:
    return request.app.state.ctx


class RawYAMLRequest(BaseModel):
    raw_yaml: str


class PreviewRequest(BaseModel):
    host_id: str
    model_id: str
    platform_key: str
    profile_name: str
    override_device_ids: list[int] | None = None
    override_host_port: int | None = None


@router.get("")
async def list_model_configs(request: Request) -> list[dict]:
    return [c.model_dump(mode="json") for c in _ctx(request).model_configs.list_configs()]


@router.get("/{model_id}")
async def get_model_config(model_id: str, request: Request) -> dict:
    try:
        cfg = _ctx(request).model_configs.get(model_id)
        raw = _ctx(request).model_configs.get_raw_yaml(model_id)
        return {"config": cfg.model_dump(mode="json"), "raw_yaml": raw}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("")
async def save_model_config(body: ModelConfigFile, request: Request) -> dict:
    path = _ctx(request).model_configs.save(body)
    return {"saved": str(path), "model_id": body.model_id}


@router.put("/{model_id}/raw")
async def save_raw_yaml(model_id: str, body: RawYAMLRequest, request: Request) -> dict:
    try:
        cfg = _ctx(request).model_configs.save_raw_yaml(model_id, body.raw_yaml)
        return {"config": cfg.model_dump(mode="json")}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/{model_id}")
async def delete_model_config(model_id: str, request: Request) -> dict:
    try:
        _ctx(request).model_configs.delete(model_id)
        return {"deleted": model_id}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/preview")
async def preview_launch_command(body: PreviewRequest, request: Request) -> dict:
    ctx = _ctx(request)
    try:
        spec = ctx.model_configs.resolve_profile(
            body.model_id,
            body.platform_key,
            body.profile_name,
            override_device_ids=body.override_device_ids,
            override_host_port=body.override_host_port,
        )
        host_row = await ctx.hosts.get_host(body.host_id)
        snap = (
            HostProbeSnapshot.model_validate(json.loads(host_row.probe_snapshot_json))
            if host_row.probe_snapshot_json
            else None
        )
        cmd = DockerCommandRenderer.build_shell_command(
            spec,
            instance_id="preview-id",
            container_name=f"xpu-{spec.model_id}-{spec.profile_name}",
            host_model_dir=f"<host_model_root>/{spec.source.default_dir_name}",
            host_snapshot=snap,
        )
        return {"command": cmd, "spec": spec.model_dump(mode="json")}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/preflight")
async def preflight_launch(body: PreviewRequest, request: Request) -> dict:
    ctx = _ctx(request)
    try:
        spec = ctx.model_configs.resolve_profile(
            body.model_id,
            body.platform_key,
            body.profile_name,
            override_device_ids=body.override_device_ids,
            override_host_port=body.override_host_port,
        )
        return await ctx.containers.preflight_check(body.host_id, spec)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
