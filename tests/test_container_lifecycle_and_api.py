"""Integration tests for ContainerManager lifecycle, log archival before delete, and FastAPI routes."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from xpu_pilot.api.app import create_app
from xpu_pilot.cli.app import app as cli_app
from xpu_pilot.db.models import ManagedContainer
from xpu_pilot.executors.base import CmdResult, ProgressCallback
from xpu_pilot.services.context import AppContext


class _FakeExecutor:
    def __init__(self, responses: dict[str, CmdResult], host_id: str = "local") -> None:
        self.host_id = host_id
        self.is_local = True
        self._responses = responses

    async def run(
        self, cmd: str, *, timeout: float | None = 30.0, use_docker_privilege: bool = False
    ) -> CmdResult:
        for prefix, result in self._responses.items():
            if prefix in cmd:
                return result
        return CmdResult(exit_code=1, stdout="", stderr=f"Unmocked: {cmd}")

    async def stream(self, cmd: str, *, use_docker_privilege: bool = False) -> AsyncIterator[str]:
        if False:
            yield ""

    async def disk_free_bytes(self, target_dir: str) -> int:
        return 100 * 1024**3

    async def upload_file_resumable(
        self,
        local_path: Path,
        remote_path: str,
        progress_cb: ProgressCallback | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> None:
        return None

    async def sync_dir_resumable(
        self,
        local_dir: Path,
        remote_dir: str,
        progress_cb: ProgressCallback | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> None:
        return None

    async def close(self) -> None:
        return None


async def test_container_delete_archives_logs_and_reconciles(tmp_path: Path) -> None:
    ctx = await AppContext.create(workspace=tmp_path)
    try:
        fake_exec = _FakeExecutor(
            responses={
                "docker logs": CmdResult(0, "2026-12-08T00:00:00Z INFO model loaded\n", ""),
                "docker rm -f": CmdResult(0, "cid-123\n", ""),
                "docker stop": CmdResult(0, "cid-123\n", ""),
                "docker ps -a": CmdResult(
                    0,
                    json.dumps(
                        {
                            "ID": "cid-recovered",
                            "Names": "xpu-recovered",
                            "Image": "vllm/vllm-openai:v0.7.3",
                            "State": "running",
                            "Status": "Up 5 minutes",
                            "Labels": "xpu-pilot.managed=true,xpu-pilot.instance_id=inst-rec,xpu-pilot.model=qwen,xpu-pilot.platform=linux-nvidia,xpu-pilot.profile=tp2,xpu-pilot.engine=vllm",
                        }
                    )
                    + "\n",
                    "",
                ),
            },
            host_id="local",
        )
        ctx.hosts._executors["local"] = fake_exec

        async with ctx.db.session() as session:
            session.add(
                ManagedContainer(
                    id="inst-test1",
                    host_id="local",
                    container_id="cid-123",
                    container_name="xpu-qwen-tp2",
                    model_id="qwen2.5-32b",
                    platform_key="linux-nvidia",
                    profile_name="tp2",
                    engine="vllm",
                    image="vllm/vllm-openai:v0.7.3",
                    device_ids_json="[0, 1]",
                    host_port=8000,
                    container_port=8000,
                    docker_run_cmd="docker run ...",
                    profile_snapshot_json="{}",
                    container_status="running",
                    service_status="ready",
                )
            )

        # Reconcile should recover cid-recovered via Docker labels
        instances = await ctx.containers.list_instances(host_id="local", reconcile=True)
        assert any(i["id"] == "inst-rec" for i in instances)

        # Deleting inst-test1 must archive logs BEFORE docker rm -f
        deleted = await ctx.containers.delete_container("inst-test1")
        assert deleted["container_status"] == "removed"
        archive_path = Path(deleted["archived_log_path"])
        assert archive_path.is_file()
        assert "INFO model loaded" in archive_path.read_text(encoding="utf-8")
    finally:
        await ctx.close()


async def test_fastapi_routes_crud(tmp_path: Path) -> None:
    fastapi_app = create_app(workspace=tmp_path, start_poller=False)
    async with fastapi_app.router.lifespan_context(fastapi_app):
        transport = httpx.ASGITransport(app=fastapi_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            r = await client.get("/api/health")
            assert r.status_code == 200
            assert r.json() == {"status": "ok"}

            hosts = await client.get("/api/hosts")
            assert hosts.status_code == 200
            assert any(h["id"] == "local" for h in hosts.json())

            settings = await client.get("/api/settings")
            assert settings.status_code == 200
            assert settings.json()["remote_cleanup_image_archive"] is True


def test_cli_help() -> None:
    runner = CliRunner()
    res = runner.invoke(cli_app, ["--help"])
    assert res.exit_code == 0
    assert "serve" in res.stdout
    assert "up" in res.stdout
    assert "ps" in res.stdout


def test_ws_events_exits_cleanly_on_disconnect(tmp_path: Path) -> None:
    fastapi_app = create_app(workspace=tmp_path, start_poller=False)
    with TestClient(fastapi_app) as client:
        with client.websocket_connect("/api/ws/events") as ws:
            ctx: AppContext = fastapi_app.state.ctx
            assert len(ctx.task_engine._subscribers) == 1
            ctx.task_engine._broadcast({"type": "ping", "ok": True})
            assert ws.receive_json() == {"type": "ping", "ok": True}
        assert len(fastapi_app.state.ctx.task_engine._subscribers) == 0


def test_ws_container_logs_exits_cleanly_on_disconnect(tmp_path: Path, monkeypatch) -> None:
    fastapi_app = create_app(workspace=tmp_path, start_poller=False)

    async def _hanging_stream_logs(
        self, instance_id: str, tail: int = 200, follow: bool = True
    ) -> AsyncIterator[str]:
        yield "first log line"
        await asyncio.sleep(60)

    with TestClient(fastapi_app) as client:
        monkeypatch.setattr(
            type(fastapi_app.state.ctx.containers),
            "stream_logs",
            _hanging_stream_logs,
        )
        with client.websocket_connect("/api/containers/ws/inst-1/logs") as ws:
            assert ws.receive_text() == "first log line"
