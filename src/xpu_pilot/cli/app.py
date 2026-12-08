"""Main Typer CLI entrypoint for xpu-pilot."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Coroutine
from typing import Any

import typer
import uvicorn
from rich.console import Console
from rich.table import Table

from xpu_pilot.api.app import create_app
from xpu_pilot.models_hub.scanner import scan_host_model_weights
from xpu_pilot.services.context import AppContext

app = typer.Typer(name="xpu-pilot", help="Cross-platform Docker model deployment and service pilot.")
host_app = typer.Typer(help="Manage local and SSH remote hosts.")
image_app = typer.Typer(help="Inspect and tag Docker base inference images.")
model_app = typer.Typer(help="Scan, download, and sync model weights.")
config_app = typer.Typer(help="Inspect model launch YAML configurations.")

app.add_typer(host_app, name="host")
app.add_typer(image_app, name="image")
app.add_typer(model_app, name="model")
app.add_typer(config_app, name="config")

console = Console()


def _run(coro: Coroutine[Any, Any, Any]) -> Any:
    return asyncio.run(coro)


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", help="Bind address for Web UI & API"),
    port: int = typer.Option(7860, help="Port for Web UI & API"),
    workspace: str | None = typer.Option(None, help="Workspace directory (defaults to CWD)"),
) -> None:
    """Start the local Web console and FastAPI backend."""
    console.print(f"[bold green]Starting XPU-Pilot Web Console at http://{host}:{port}[/bold green]")
    fastapi_app = create_app(workspace=workspace)
    uvicorn.run(
        fastapi_app,
        host=host,
        port=port,
        log_level="info",
        timeout_graceful_shutdown=3,
    )


@host_app.command("scan-ssh")
def host_scan_ssh() -> None:
    """Scan ~/.ssh/config for importable remote SSH hosts."""
    async def _impl() -> None:
        ctx = await AppContext.create()
        try:
            candidates = ctx.hosts.scan_ssh_config_candidates()
            table = Table(title="~/.ssh/config Host Candidates")
            table.add_column("Alias")
            table.add_column("HostName")
            table.add_column("Port")
            table.add_column("User")
            table.add_column("ProxyJump")
            for c in candidates:
                table.add_row(c.alias, c.hostname, str(c.port), c.user or "-", c.proxy_jump or "-")
            console.print(table)
        finally:
            await ctx.close()

    _run(_impl())


@host_app.command("list")
def host_list() -> None:
    """List all managed hosts and their latest probed status."""
    async def _impl() -> None:
        ctx = await AppContext.create()
        try:
            hosts = await ctx.hosts.list_hosts()
            table = Table(title="Managed Hosts")
            table.add_column("ID")
            table.add_column("Name")
            table.add_column("OS / Arch")
            table.add_column("Docker")
            table.add_column("XPU")
            for h in hosts:
                snap = h.get("probe_snapshot") or {}
                sys_info = snap.get("system") or {}
                os_str = f"{sys_info.get('distro_name', '-')} ({sys_info.get('oci_platform', '-')})" if sys_info else "Not probed"
                dk = snap.get("docker") or {}
                dk_str = f"v{dk.get('version', '?')}" if dk.get("daemon_running") else ("Stopped" if dk else "-")
                xpu_parts = [
                    f"{x['vendor']}:{len(x['devices'])}"
                    for x in (snap.get("xpu_summaries") or [])
                    if x.get("available")
                ]
                table.add_row(h["id"], h["name"], os_str, dk_str, ", ".join(xpu_parts) or "CPU")
            console.print(table)
        finally:
            await ctx.close()

    _run(_impl())


@host_app.command("add")
def host_add(
    name: str = typer.Argument(..., help="Display name or SSH alias"),
    ssh_host: str = typer.Option(..., "--host", help="SSH hostname or IP"),
    port: int = typer.Option(22, "--port"),
    user: str | None = typer.Option(None, "--user"),
    identity_file: str | None = typer.Option(None, "--identity"),
    proxy_jump: str | None = typer.Option(None, "--jump"),
    sudo_docker: bool = typer.Option(False, "--sudo-docker"),
    offline: bool = typer.Option(False, "--offline"),
) -> None:
    """Add an SSH host and automatically probe its platform & Docker environment."""
    async def _impl() -> None:
        ctx = await AppContext.create()
        try:
            res = await ctx.hosts.add_ssh_host(
                name=name,
                ssh_host=ssh_host,
                ssh_port=port,
                ssh_user=user,
                ssh_identity_file=identity_file,
                ssh_proxy_jump=proxy_jump,
                use_sudo_docker=sudo_docker,
                offline_mode=offline,
                auto_probe=True,
            )
            console.print(f"[green]Added host {res['name']} ({res['id']})[/green]")
        finally:
            await ctx.close()

    _run(_impl())


@host_app.command("probe")
def host_probe(host_id: str = typer.Argument("local", help="Host ID or name")) -> None:
    """Probe platform, XPU devices, and Docker images on a host."""
    async def _impl() -> None:
        ctx = await AppContext.create()
        try:
            snap = await ctx.hosts.probe_and_save(host_id)
            console.print_json(snap.model_dump_json(indent=2))
        finally:
            await ctx.close()

    _run(_impl())


@image_app.command("list")
def image_list(host_id: str = typer.Option("local", "--host", help="Host ID or name")) -> None:
    """List Docker images on a host with detected/manual inference engine tags."""
    async def _impl() -> None:
        ctx = await AppContext.create()
        try:
            snap = await ctx.hosts.probe_and_save(host_id)
            table = Table(title=f"Docker Images on {host_id}")
            table.add_column("Image")
            table.add_column("Size")
            table.add_column("Engine")
            for img in snap.docker.images:
                eng = img.manual_engine or img.detected_engine or "-"
                table.add_row(img.full_ref, img.size, eng)
            console.print(table)
        finally:
            await ctx.close()

    _run(_impl())


@image_app.command("tag-engine")
def image_tag_engine(
    host_id: str = typer.Option("local", "--host"),
    image_ref: str = typer.Argument(...),
    engine: str = typer.Argument(..., help="Engine label (e.g. vllm, vllm-ascend, sglang)"),
) -> None:
    """Manually tag a private/custom Docker image as a specific inference engine."""
    async def _impl() -> None:
        ctx = await AppContext.create()
        try:
            row = await ctx.hosts.get_host(host_id)
            await ctx.hosts.set_image_engine_tag(row.id, image_ref, engine)
            console.print(f"[green]Tagged {image_ref} as {engine} on {row.name}[/green]")
        finally:
            await ctx.close()

    _run(_impl())


@model_app.command("list")
def model_list(host_id: str = typer.Option("local", "--host")) -> None:
    """Scan configured model root directories on a host."""
    async def _impl() -> None:
        ctx = await AppContext.create()
        try:
            row = await ctx.hosts.get_host(host_id)
            ex = await ctx.hosts.get_executor(row.id)
            roots = json.loads(row.model_root_dirs_json or "[]")
            items = await scan_host_model_weights(ex, roots)
            table = Table(title=f"Model Weights on {row.name}")
            table.add_column("Name")
            table.add_column("Path")
            table.add_column("Size (GB)")
            for item in items:
                table.add_row(item.name, item.full_path, f"{item.size_bytes / (1024**3):.2f}")
            console.print(table)
        finally:
            await ctx.close()

    _run(_impl())


@config_app.command("list")
def config_list() -> None:
    """List available model launch YAML configurations."""
    async def _impl() -> None:
        ctx = await AppContext.create()
        try:
            cfgs = ctx.model_configs.list_configs()
            table = Table(title="Model Launch Configurations")
            table.add_column("Model ID")
            table.add_column("Platforms & Profiles")
            for c in cfgs:
                summary = "; ".join(
                    f"{pk}: [{', '.join(pv.profiles.keys())}]"
                    for pk, pv in c.platforms.items()
                )
                table.add_row(c.model_id, summary)
            console.print(table)
        finally:
            await ctx.close()

    _run(_impl())


@app.command()
def up(
    model_id: str = typer.Argument(...),
    platform: str = typer.Option(..., "--platform", "-P"),
    profile: str = typer.Option(..., "--profile", "-p"),
    host: str = typer.Option("local", "--host", "-H"),
    port: int | None = typer.Option(None, "--port"),
) -> None:
    """Launch a model container using a configured platform/profile."""
    async def _impl() -> None:
        ctx = await AppContext.create()
        try:
            row = await ctx.hosts.get_host(host)
            task_id = await ctx.containers.launch_async(
                host_id=row.id,
                model_id=model_id,
                platform_key=platform,
                profile_name=profile,
                override_host_port=port,
            )
            console.print(f"Submitted launch task [cyan]{task_id}[/cyan], waiting for completion...")
            res = await ctx.task_engine.wait(task_id)
            if res and res["status"] == "succeeded":
                console.print(f"[green]Launched successfully: {res.get('result')}[/green]")
            else:
                console.print(f"[red]Launch failed: {res.get('error') if res else 'unknown'}[/red]")
                raise typer.Exit(1)
        finally:
            await ctx.close()

    _run(_impl())


@app.command()
def ps(host: str | None = typer.Option(None, "--host", "-H")) -> None:
    """List managed model containers and their service readiness."""
    async def _impl() -> None:
        ctx = await AppContext.create()
        try:
            host_id = (await ctx.hosts.get_host(host)).id if host else None
            items = await ctx.containers.list_instances(host_id=host_id, reconcile=True)
            table = Table(title="Managed Model Containers")
            table.add_column("Instance ID")
            table.add_column("Host")
            table.add_column("Model / Profile")
            table.add_column("Port")
            table.add_column("Container")
            table.add_column("Service")
            for it in items:
                table.add_row(
                    it["id"],
                    it["host_id"],
                    f"{it['model_id']} ({it['profile_name']})",
                    str(it["host_port"] or "-"),
                    it["container_status"],
                    it["service_status"],
                )
            console.print(table)
        finally:
            await ctx.close()

    _run(_impl())


@app.command()
def stop(instance_id: str = typer.Argument(...)) -> None:
    """Stop a managed container."""
    async def _impl() -> None:
        ctx = await AppContext.create()
        try:
            res = await ctx.containers.stop_container(instance_id)
            console.print(f"[yellow]Stopped {res['container_name']}[/yellow]")
        finally:
            await ctx.close()

    _run(_impl())


@app.command()
def start(instance_id: str = typer.Argument(...)) -> None:
    """Start a stopped managed container."""
    async def _impl() -> None:
        ctx = await AppContext.create()
        try:
            res = await ctx.containers.start_container(instance_id)
            console.print(f"[green]Started {res['container_name']}[/green]")
        finally:
            await ctx.close()

    _run(_impl())


@app.command()
def restart(instance_id: str = typer.Argument(...)) -> None:
    """Restart a managed container."""
    async def _impl() -> None:
        ctx = await AppContext.create()
        try:
            res = await ctx.containers.restart_container(instance_id)
            console.print(f"[green]Restarted {res['container_name']}[/green]")
        finally:
            await ctx.close()

    _run(_impl())


@app.command()
def rm(instance_id: str = typer.Argument(...)) -> None:
    """Archive container logs locally and delete the container."""
    async def _impl() -> None:
        ctx = await AppContext.create()
        try:
            res = await ctx.containers.delete_container(instance_id)
            console.print(
                f"[red]Deleted {res['container_name']}[/red]; "
                f"archived logs at {res.get('archived_log_path')}"
            )
        finally:
            await ctx.close()

    _run(_impl())


@app.command()
def logs(
    instance_id: str = typer.Argument(...),
    follow: bool = typer.Option(False, "--follow", "-f"),
    tail: int = typer.Option(200, "--tail", "-n"),
) -> None:
    """View live or archived container logs."""
    async def _impl() -> None:
        ctx = await AppContext.create()
        try:
            async for line in ctx.containers.stream_logs(instance_id, tail=tail, follow=follow):
                console.print(line, markup=False)
        finally:
            await ctx.close()

    _run(_impl())


def main() -> None:
    app()


if __name__ == "__main__":
    main()
