"""Async pipeline task engine with SQLite persistence, WebSocket broadcast, and cancellation."""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import select

from xpu_pilot.core.logging import create_task_file_logger
from xpu_pilot.db.models import TaskRecord
from xpu_pilot.db.session import Database
from xpu_pilot.executors.base import CancelledTransferError


@dataclass
class TaskContext:
    """Execution context passed to background task coroutines."""

    task_id: str
    logger: logging.Logger
    cancel_event: asyncio.Event
    _engine: TaskEngine

    async def report(
        self,
        *,
        stage: str | None = None,
        progress_pct: float | None = None,
        speed_bps: float | None = None,
        eta_seconds: float | None = None,
        message: str | None = None,
    ) -> None:
        if message:
            self.logger.info(message)
        await self._engine.update_progress(
            self.task_id,
            stage=stage,
            progress_pct=progress_pct,
            speed_bps=speed_bps,
            eta_seconds=eta_seconds,
            message=message,
        )

    def check_cancelled(self) -> None:
        if self.cancel_event.is_set():
            raise CancelledTransferError("Task cancelled by user")


class TaskEngine:
    """Manages async background tasks, event subscribers, and task cancellation."""

    def __init__(self, db: Database, task_logs_dir: Path) -> None:
        self._db = db
        self._task_logs_dir = task_logs_dir
        self._task_logs_dir.mkdir(parents=True, exist_ok=True)
        self._running: dict[str, asyncio.Task[Any]] = {}
        self._cancel_events: dict[str, asyncio.Event] = {}
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=256)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        self._subscribers.discard(q)

    def _broadcast(self, event: dict[str, Any]) -> None:
        for q in list(self._subscribers):
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                pass

    async def submit(
        self,
        *,
        task_type: str,
        title: str,
        host_id: str | None,
        coro_fn: Callable[[TaskContext], Awaitable[dict[str, Any] | None]],
    ) -> str:
        task_id = uuid.uuid4().hex[:12]
        log_path = self._task_logs_dir / f"{task_id}.log"
        async with self._db.session() as session:
            session.add(
                TaskRecord(
                    id=task_id,
                    task_type=task_type,
                    title=title,
                    host_id=host_id,
                    status="pending",
                    stage="queued",
                    progress_pct=0.0,
                    log_file=str(log_path),
                )
            )

        cancel_event = asyncio.Event()
        self._cancel_events[task_id] = cancel_event

        async def _runner() -> None:
            logger, handler = create_task_file_logger(log_path)
            ctx = TaskContext(
                task_id=task_id,
                logger=logger,
                cancel_event=cancel_event,
                _engine=self,
            )
            await self._set_status(task_id, status="running", stage="starting", progress_pct=0.0)
            try:
                result = await coro_fn(ctx)
                await self._set_status(
                    task_id,
                    status="succeeded",
                    stage="completed",
                    progress_pct=100.0,
                    result_json=json.dumps(result or {}),
                    message="Completed",
                )
            except CancelledTransferError as exc:
                logger.warning("Task cancelled: %s", exc)
                await self._set_status(
                    task_id,
                    status="cancelled",
                    stage="cancelled",
                    error=str(exc),
                    message="Cancelled by user",
                )
            except Exception as exc:
                logger.exception("Task failed: %s", exc)
                await self._set_status(
                    task_id,
                    status="failed",
                    stage="failed",
                    error=str(exc),
                    message=str(exc),
                )
            finally:
                logger.removeHandler(handler)
                handler.close()
                self._running.pop(task_id, None)
                self._cancel_events.pop(task_id, None)

        self._running[task_id] = asyncio.create_task(_runner(), name=f"task-{task_id}")
        return task_id

    async def _set_status(
        self,
        task_id: str,
        *,
        status: str,
        stage: str,
        progress_pct: float | None = None,
        error: str | None = None,
        message: str | None = None,
        result_json: str | None = None,
    ) -> None:
        async with self._db.session() as session:
            row = await session.get(TaskRecord, task_id)
            if not row:
                return
            row.status = status
            row.stage = stage
            if progress_pct is not None:
                row.progress_pct = progress_pct
            if error is not None:
                row.error = error
            if message is not None:
                row.message = message
            if result_json is not None:
                row.result_json = result_json
            payload = self._serialize(row)
        self._broadcast({"type": "task_update", "task": payload})

    async def update_progress(
        self,
        task_id: str,
        *,
        stage: str | None = None,
        progress_pct: float | None = None,
        speed_bps: float | None = None,
        eta_seconds: float | None = None,
        message: str | None = None,
    ) -> None:
        async with self._db.session() as session:
            row = await session.get(TaskRecord, task_id)
            if not row:
                return
            if stage is not None:
                row.stage = stage
            if progress_pct is not None:
                row.progress_pct = round(min(max(progress_pct, 0.0), 100.0), 2)
            if speed_bps is not None:
                row.speed_bps = speed_bps
            if eta_seconds is not None:
                row.eta_seconds = eta_seconds
            if message is not None:
                row.message = message
            payload = self._serialize(row)
        self._broadcast({"type": "task_update", "task": payload})

    async def cancel(self, task_id: str) -> bool:
        ev = self._cancel_events.get(task_id)
        if ev is not None:
            ev.set()
            return True
        return False

    async def wait(self, task_id: str) -> dict[str, Any] | None:
        t = self._running.get(task_id)
        if t is not None:
            await t
        return await self.get_task(task_id)

    async def get_task(self, task_id: str) -> dict[str, Any] | None:
        async with self._db.session() as session:
            row = await session.get(TaskRecord, task_id)
            return self._serialize(row) if row else None

    async def list_tasks(self, limit: int = 50) -> list[dict[str, Any]]:
        async with self._db.session() as session:
            stmt = select(TaskRecord).order_by(TaskRecord.created_at.desc()).limit(limit)
            rows = (await session.execute(stmt)).scalars().all()
            return [self._serialize(r) for r in rows]

    @staticmethod
    def _serialize(row: TaskRecord) -> dict[str, Any]:
        return {
            "id": row.id,
            "task_type": row.task_type,
            "title": row.title,
            "host_id": row.host_id,
            "status": row.status,
            "stage": row.stage,
            "progress_pct": row.progress_pct,
            "speed_bps": row.speed_bps,
            "eta_seconds": row.eta_seconds,
            "message": row.message,
            "error": row.error,
            "log_file": row.log_file,
            "result": json.loads(row.result_json) if row.result_json else None,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }
