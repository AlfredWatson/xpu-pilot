"""Model weights downloader supporting ModelScope HTTP API (resumable) and HuggingFace Hub."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from pathlib import Path

import httpx
from huggingface_hub import snapshot_download

from xpu_pilot.executors.base import CancelledTransferError

DownloadProgressCB = Callable[[int, int, float, str], None]


class HubDownloader:
    """Downloads model repositories from ModelScope or HuggingFace to a local directory."""

    def __init__(
        self,
        *,
        proxy_url: str | None = None,
        hf_endpoint: str = "https://huggingface.co",
        hf_token: str | None = None,
        modelscope_endpoint: str = "https://modelscope.cn",
        modelscope_token: str | None = None,
    ) -> None:
        self._proxy_url = proxy_url
        self._hf_endpoint = hf_endpoint.rstrip("/")
        self._hf_token = hf_token
        self._ms_endpoint = modelscope_endpoint.rstrip("/")
        self._ms_token = modelscope_token

    async def download_modelscope(
        self,
        repo_id: str,
        dest_dir: Path,
        revision: str = "master",
        *,
        progress_cb: DownloadProgressCB | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> Path:
        """Download a ModelScope model repository with resumable per-file transfers."""
        dest_dir.mkdir(parents=True, exist_ok=True)
        headers: dict[str, str] = {"User-Agent": "xpu-pilot/0.1.0"}
        if self._ms_token:
            headers["Authorization"] = f"Bearer {self._ms_token}"

        client_kwargs: dict = {"timeout": httpx.Timeout(60.0, read=300.0), "headers": headers}
        if self._proxy_url:
            client_kwargs["proxy"] = self._proxy_url

        async with httpx.AsyncClient(**client_kwargs) as client:
            files_url = f"{self._ms_endpoint}/api/v1/models/{repo_id}/repo/files"
            resp = await client.get(files_url, params={"Revision": revision, "Recursive": "True"})
            resp.raise_for_status()
            payload = resp.json()
            file_items = [
                f for f in (payload.get("Data", {}) or {}).get("Files", [])
                if f.get("Type") != "tree"
            ]
            total_bytes = sum(int(f.get("Size") or 0) for f in file_items)
            done_bytes = 0
            start_ts = time.monotonic()

            for item in file_items:
                if cancel_event and cancel_event.is_set():
                    raise CancelledTransferError("ModelScope download cancelled")

                rel_path = item["Path"]
                expected_size = int(item.get("Size") or 0)
                target_file = dest_dir / rel_path
                target_file.parent.mkdir(parents=True, exist_ok=True)

                if target_file.exists() and expected_size > 0 and target_file.stat().st_size == expected_size:
                    done_bytes += expected_size
                    if progress_cb:
                        elapsed = max(time.monotonic() - start_ts, 0.001)
                        progress_cb(done_bytes, total_bytes, done_bytes / elapsed, f"Verified {rel_path}")
                    continue

                part_file = target_file.with_name(f"{target_file.name}.part")
                offset = part_file.stat().st_size if part_file.exists() else 0
                dl_headers = dict(headers)
                if offset > 0:
                    dl_headers["Range"] = f"bytes={offset}-"

                dl_url = f"{self._ms_endpoint}/api/v1/models/{repo_id}/repo"
                async with client.stream(
                    "GET",
                    dl_url,
                    params={"Revision": revision, "FilePath": rel_path},
                    headers=dl_headers,
                    follow_redirects=True,
                ) as f_resp:
                    f_resp.raise_for_status()
                    mode = "ab" if (offset > 0 and f_resp.status_code == 206) else "wb"
                    if mode == "wb":
                        offset = 0
                    with part_file.open(mode) as fh:
                        async for chunk in f_resp.aiter_bytes(chunk_size=256 * 1024):
                            if cancel_event and cancel_event.is_set():
                                raise CancelledTransferError("ModelScope download cancelled")
                            fh.write(chunk)
                            offset += len(chunk)
                            if progress_cb:
                                elapsed = max(time.monotonic() - start_ts, 0.001)
                                cur_total = done_bytes + offset
                                progress_cb(
                                    cur_total,
                                    total_bytes,
                                    cur_total / elapsed,
                                    f"Downloading {rel_path}",
                                )

                part_file.replace(target_file)
                done_bytes += target_file.stat().st_size

        return dest_dir

    async def download_huggingface(
        self,
        repo_id: str,
        dest_dir: Path,
        revision: str | None = None,
        *,
        progress_cb: DownloadProgressCB | None = None,
    ) -> Path:
        """Download a HuggingFace model repository via huggingface_hub.snapshot_download."""
        dest_dir.mkdir(parents=True, exist_ok=True)
        if progress_cb:
            progress_cb(0, 100, 0.0, f"Downloading {repo_id} from {self._hf_endpoint}...")

        await asyncio.to_thread(
            snapshot_download,
            repo_id=repo_id,
            revision=revision,
            local_dir=str(dest_dir),
            endpoint=self._hf_endpoint,
            token=self._hf_token,
        )
        if progress_cb:
            progress_cb(100, 100, 0.0, f"Downloaded {repo_id}")
        return dest_dir
