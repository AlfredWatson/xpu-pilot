"""FastAPI application factory with lifespan, optional bearer auth, and embedded Web UI static hosting."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from xpu_pilot.api.routes_assets import router as assets_router
from xpu_pilot.api.routes_configs import router as configs_router
from xpu_pilot.api.routes_containers import router as containers_router
from xpu_pilot.api.routes_hosts import router as hosts_router
from xpu_pilot.api.routes_playground import router as playground_router
from xpu_pilot.api.routes_tasks_settings import router as tasks_settings_router
from xpu_pilot.services.context import AppContext

_WEB_DIST_DIR = Path(__file__).resolve().parent.parent / "web_dist"


def create_app(workspace: str | Path | None = None, *, start_poller: bool = True) -> FastAPI:
    """Create and configure the FastAPI application."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        ctx = await AppContext.create(workspace=workspace)
        app.state.ctx = ctx
        if start_poller:
            ctx.readiness.start()
        try:
            yield
        finally:
            await ctx.close()

    app = FastAPI(title="XPU-Pilot API", version="0.1.0", lifespan=lifespan)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def optional_token_auth(request: Request, call_next):
        if request.url.path.startswith("/api/") and request.url.path != "/api/health":
            ctx: AppContext | None = getattr(request.app.state, "ctx", None)
            if ctx is not None:
                settings = ctx.settings_mgr.load()
                token = ctx.settings_mgr.get_decrypted_web_token(settings)
                if token:
                    auth_hdr = request.headers.get("Authorization", "")
                    if auth_hdr != f"Bearer {token}":
                        return JSONResponse(status_code=401, content={"detail": "Unauthorized"})
        return await call_next(request)

    @app.get("/api/health")
    async def api_health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(hosts_router)
    app.include_router(assets_router)
    app.include_router(configs_router)
    app.include_router(containers_router)
    app.include_router(playground_router)
    app.include_router(tasks_settings_router)

    if _WEB_DIST_DIR.is_dir():
        assets_dir = _WEB_DIST_DIR / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}")
        async def serve_spa(full_path: str):
            candidate = (_WEB_DIST_DIR / full_path).resolve()
            if full_path and candidate.is_file() and _WEB_DIST_DIR.resolve() in candidate.parents:
                return FileResponse(str(candidate))
            index_file = _WEB_DIST_DIR / "index.html"
            if index_file.is_file():
                return FileResponse(str(index_file))
            return JSONResponse(status_code=404, content={"detail": "Web UI not built"})

    return app
