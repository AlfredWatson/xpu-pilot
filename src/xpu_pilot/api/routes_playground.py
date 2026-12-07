"""Playground streaming chat proxy and client code snippet routes."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from xpu_pilot.services.context import AppContext

router = APIRouter(prefix="/api/playground", tags=["playground"])


def _ctx(request: Request) -> AppContext:
    return request.app.state.ctx


class ChatRequest(BaseModel):
    instance_id: str
    messages: list[dict[str, str]]
    model_name: str | None = None
    temperature: float = 0.7
    max_tokens: int = 512


@router.get("/{instance_id}/snippets")
async def get_snippets(instance_id: str, request: Request) -> dict:
    try:
        return await _ctx(request).playground.build_snippets(instance_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/chat")
async def chat_stream(body: ChatRequest, request: Request) -> StreamingResponse:
    ctx = _ctx(request)
    return StreamingResponse(
        ctx.playground.stream_chat(
            instance_id=body.instance_id,
            messages=body.messages,
            model_name=body.model_name,
            temperature=body.temperature,
            max_tokens=body.max_tokens,
        ),
        media_type="text/event-stream",
    )
