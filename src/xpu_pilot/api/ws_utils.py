"""Shared WebSocket lifecycle helpers to avoid hanging handlers on disconnect or shutdown."""

from __future__ import annotations

from collections.abc import Coroutine
from typing import Any

import anyio
from fastapi import WebSocket, WebSocketDisconnect


async def _wait_ws_disconnect(websocket: WebSocket) -> None:
    try:
        while True:
            msg = await websocket.receive()
            if msg.get("type") == "websocket.disconnect":
                return
    except (WebSocketDisconnect, RuntimeError):
        return


async def run_until_ws_disconnect(websocket: WebSocket, coro: Coroutine[Any, Any, None]) -> None:
    """Run ``coro`` until it completes or the WebSocket connection closes."""
    worker_exc: BaseException | None = None
    cancelled_exc = anyio.get_cancelled_exc_class()

    async with anyio.create_task_group() as tg:

        async def _run_worker() -> None:
            nonlocal worker_exc
            try:
                await coro
            except cancelled_exc:
                raise
            except BaseException as exc:
                worker_exc = exc
            finally:
                tg.cancel_scope.cancel()

        async def _run_watcher() -> None:
            try:
                await _wait_ws_disconnect(websocket)
            finally:
                tg.cancel_scope.cancel()

        tg.start_soon(_run_worker)
        tg.start_soon(_run_watcher)

    if worker_exc is not None:
        raise worker_exc
