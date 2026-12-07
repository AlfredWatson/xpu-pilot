"""Playground streaming chat proxy with TTFT/throughput metrics and SDK snippet generation."""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx

from xpu_pilot.services.container_manager import ContainerManager
from xpu_pilot.services.tunnel_manager import SSHTunnelManager


class PlaygroundService:
    """Proxies chat/embedding requests to ready model containers and generates client code snippets."""

    def __init__(self, containers: ContainerManager, tunnels: SSHTunnelManager) -> None:
        self._containers = containers
        self._tunnels = tunnels

    async def resolve_endpoint(self, instance_id: str) -> str:
        row = await self._containers.get_instance(instance_id)
        if not row.host_port:
            raise ValueError("Instance has no exposed host_port")
        if row.host_id == "local":
            return f"http://127.0.0.1:{row.host_port}"
        tun = self._tunnels.get_for_instance(row.id)
        if not tun:
            tun = await self._tunnels.open_tunnel(
                instance_id=row.id,
                host_id=row.host_id,
                remote_port=row.host_port,
            )
        return tun["local_url"]

    async def stream_chat(
        self,
        *,
        instance_id: str,
        messages: list[dict[str, str]],
        model_name: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 512,
    ) -> AsyncIterator[str]:
        row = await self._containers.get_instance(instance_id)
        base_url = await self.resolve_endpoint(instance_id)
        served_model = model_name or row.model_id

        payload = {
            "model": served_model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }

        start_ts = time.monotonic()
        first_token_ts: float | None = None
        token_chunks = 0

        async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, read=120.0)) as client:
            async with client.stream("POST", f"{base_url}/v1/chat/completions", json=payload) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    data_str = line[6:].strip()
                    if data_str == "[DONE]":
                        elapsed = max(time.monotonic() - start_ts, 0.001)
                        ttft_ms = round(((first_token_ts or start_ts) - start_ts) * 1000.0, 1)
                        tps = round(token_chunks / elapsed, 2)
                        yield f"data: {json.dumps({'xpu_pilot_metrics': {'ttft_ms': ttft_ms, 'tokens_per_sec': tps, 'chunks': token_chunks}})}\n\n"
                        yield "data: [DONE]\n\n"
                        break
                    if first_token_ts is None:
                        first_token_ts = time.monotonic()
                    token_chunks += 1
                    yield f"data: {data_str}\n\n"

    async def build_snippets(self, instance_id: str) -> dict[str, Any]:
        row = await self._containers.get_instance(instance_id)
        tun = self._tunnels.get_for_instance(row.id)
        endpoint = tun["local_url"] if tun else f"http://127.0.0.1:{row.host_port or 8000}"

        curl_cmd = (
            f"curl {endpoint}/v1/chat/completions \\\n"
            f"  -H 'Content-Type: application/json' \\\n"
            f"  -d '{{\"model\": \"{row.model_id}\", \"messages\": [{{\"role\": \"user\", \"content\": \"Hello!\"}}]}}'"
        )
        python_sdk = (
            "from openai import OpenAI\n\n"
            f"client = OpenAI(base_url=\"{endpoint}/v1\", api_key=\"EMPTY\")\n"
            "resp = client.chat.completions.create(\n"
            f"    model=\"{row.model_id}\",\n"
            "    messages=[{\"role\": \"user\", \"content\": \"Hello!\"}],\n"
            ")\n"
            "print(resp.choices[0].message.content)\n"
        )
        return {"endpoint": endpoint, "curl": curl_cmd, "python": python_sdk}
