"""Pure-Python cross-architecture OCI Registry v2 puller producing docker-load .tar.gz archives."""

from __future__ import annotations

import asyncio
import gzip
import hashlib
import io
import json
import re
import shlex
import tarfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx

from xpu_pilot.executors.base import CancelledTransferError
from xpu_pilot.executors.local import LocalExecutor

OCIProgressCallback = Callable[[int, int, float, str], None]  # (done_bytes, total_bytes, speed_bps, stage_msg)

_ACCEPT_MANIFESTS = ", ".join(
    [
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    ]
)

_WWW_AUTH_RE = re.compile(r'(\w+)="([^"]*)"')


@dataclass(frozen=True)
class ImageReference:
    registry: str
    repository: str
    tag: str
    original: str

    @property
    def api_registry(self) -> str:
        if self.registry in ("docker.io", "index.docker.io"):
            return "registry-1.docker.io"
        return self.registry

    @property
    def repo_tag(self) -> str:
        if self.registry in ("docker.io", "index.docker.io") and self.repository.startswith("library/"):
            short = self.repository[len("library/") :]
            return f"{short}:{self.tag}"
        if self.registry in ("docker.io", "index.docker.io"):
            return f"{self.repository}:{self.tag}"
        return f"{self.registry}/{self.repository}:{self.tag}"


def parse_image_ref(image_ref: str) -> ImageReference:
    """Parse an image string (e.g. vllm/vllm-openai:v0.7.3) into registry, repo, tag."""
    ref = image_ref.strip()
    if "@" in ref:
        # Strip digest suffix for tag fallback if present
        ref_no_digest, _ = ref.split("@", 1)
    else:
        ref_no_digest = ref

    last_slash = ref_no_digest.rfind("/")
    last_colon = ref_no_digest.rfind(":")
    if last_colon > last_slash:
        name_part = ref_no_digest[:last_colon]
        tag = ref_no_digest[last_colon + 1 :]
    else:
        name_part = ref_no_digest
        tag = "latest"

    parts = name_part.split("/", 1)
    if len(parts) == 1:
        registry = "docker.io"
        repository = f"library/{parts[0]}"
    elif "." in parts[0] or ":" in parts[0] or parts[0] == "localhost":
        registry = parts[0]
        repository = parts[1]
    else:
        registry = "docker.io"
        repository = name_part

    return ImageReference(registry=registry, repository=repository, tag=tag, original=image_ref)


def cache_archive_path(
    cache_dir: Path,
    image_ref: str,
    target_platform: str,
) -> Path:
    """Compute deterministic cache archive path encoding repo, tag, os, and arch."""
    parsed = parse_image_ref(image_ref)
    os_name, _, arch_name = target_platform.partition("/")
    safe_name = f"{parsed.registry}__{parsed.repository}__{parsed.tag}".replace("/", "_").replace(":", "_")
    safe_plat = f"{os_name}_{arch_name or 'amd64'}".replace("/", "_")
    return cache_dir / f"{safe_name}__{safe_plat}.tar.gz"


def _parse_www_authenticate(header_val: str) -> tuple[str, dict[str, str]]:
    scheme, _, rest = header_val.strip().partition(" ")
    params = {k: v for k, v in _WWW_AUTH_RE.findall(rest)}
    return scheme.lower(), params


class OCIRegistryPuller:
    """Downloads multi-arch OCI images for a target os/arch without needing a local Docker daemon."""

    def __init__(
        self,
        *,
        proxy_url: str | None = None,
        registry_mirrors: dict[str, str] | None = None,
        registry_auths: dict[str, tuple[str, str, bool]] | None = None,
    ) -> None:
        self._proxy_url = proxy_url
        self._mirrors = registry_mirrors or {}
        # registry -> (username, password, insecure)
        self._auths = registry_auths or {}

    def _resolve_base_url(self, registry: str) -> str:
        target = self._mirrors.get(registry, registry)
        if target.startswith("http://") or target.startswith("https://"):
            return target.rstrip("/")
        auth = self._auths.get(registry) or self._auths.get(target)
        scheme = "http" if (auth and auth[2]) else "https"
        api_host = "registry-1.docker.io" if target in ("docker.io", "index.docker.io") else target
        return f"{scheme}://{api_host}"

    async def _auth_request(
        self,
        client: httpx.AsyncClient,
        method: str,
        url: str,
        registry: str,
        headers: dict[str, str] | None = None,
        token_cache: dict[str, str] | None = None,
    ) -> httpx.Response:
        req_headers = dict(headers or {})
        if token_cache and "token" in token_cache:
            req_headers["Authorization"] = f"Bearer {token_cache['token']}"

        resp = await client.request(method, url, headers=req_headers, follow_redirects=True)
        if resp.status_code != 401:
            return resp

        www_auth = resp.headers.get("www-authenticate", "")
        scheme, params = _parse_www_authenticate(www_auth)
        auth_entry = self._auths.get(registry)

        if scheme == "bearer" and "realm" in params:
            token_params: dict[str, str] = {}
            if "service" in params:
                token_params["service"] = params["service"]
            if "scope" in params:
                token_params["scope"] = params["scope"]
            basic_auth = (auth_entry[0], auth_entry[1]) if auth_entry else None
            tok_resp = await client.get(params["realm"], params=token_params, auth=basic_auth)
            tok_resp.raise_for_status()
            tok_json = tok_resp.json()
            token = tok_json.get("token") or tok_json.get("access_token")
            if token:
                if token_cache is not None:
                    token_cache["token"] = token
                req_headers["Authorization"] = f"Bearer {token}"
                return await client.request(method, url, headers=req_headers, follow_redirects=True)

        if scheme == "basic" and auth_entry:
            return await client.request(
                method,
                url,
                headers=req_headers,
                auth=(auth_entry[0], auth_entry[1]),
                follow_redirects=True,
            )

        return resp

    async def pull_to_archive(
        self,
        image_ref: str,
        target_platform: str,
        dest_archive: Path,
        *,
        progress_cb: OCIProgressCallback | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> Path:
        """Pull image for target_platform (e.g. linux/amd64) and write docker-load .tar.gz."""
        parsed = parse_image_ref(image_ref)
        base_url = self._resolve_base_url(parsed.registry)
        target_os, _, target_arch = target_platform.partition("/")
        target_arch = target_arch or "amd64"

        dest_archive.parent.mkdir(parents=True, exist_ok=True)
        part_file = dest_archive.with_suffix(".gz.part")

        client_kwargs: dict = {"timeout": httpx.Timeout(60.0, read=300.0)}
        if self._proxy_url:
            client_kwargs["proxy"] = self._proxy_url

        try:
            async with httpx.AsyncClient(**client_kwargs) as client:
                token_cache: dict[str, str] = {}
                manifest_url = f"{base_url}/v2/{parsed.repository}/manifests/{parsed.tag}"
                m_resp = await self._auth_request(
                    client,
                    "GET",
                    manifest_url,
                    parsed.registry,
                    headers={"Accept": _ACCEPT_MANIFESTS},
                    token_cache=token_cache,
                )
                m_resp.raise_for_status()
                manifest = m_resp.json()

                # Resolve multi-arch Manifest List / OCI Index
                if "manifests" in manifest:
                    chosen = None
                    for item in manifest["manifests"]:
                        plat = item.get("platform") or {}
                        if plat.get("os") == target_os and plat.get("architecture") == target_arch:
                            chosen = item
                            break
                    if chosen is None:
                        available = [
                            f"{m.get('platform', {}).get('os')}/{m.get('platform', {}).get('architecture')}"
                            for m in manifest["manifests"]
                        ]
                        raise RuntimeError(
                            f"Image '{image_ref}' has no manifest for {target_platform}; "
                            f"available: {', '.join(available)}"
                        )
                    sub_url = f"{base_url}/v2/{parsed.repository}/manifests/{chosen['digest']}"
                    sub_resp = await self._auth_request(
                        client,
                        "GET",
                        sub_url,
                        parsed.registry,
                        headers={"Accept": _ACCEPT_MANIFESTS},
                        token_cache=token_cache,
                    )
                    sub_resp.raise_for_status()
                    manifest = sub_resp.json()

                config_desc = manifest["config"]
                layers: list[dict] = manifest["layers"]

                # Download config JSON
                cfg_url = f"{base_url}/v2/{parsed.repository}/blobs/{config_desc['digest']}"
                cfg_resp = await self._auth_request(
                    client, "GET", cfg_url, parsed.registry, token_cache=token_cache
                )
                cfg_resp.raise_for_status()
                config_bytes = cfg_resp.content
                config_hex = config_desc["digest"].split(":", 1)[-1]
                config_filename = f"{config_hex}.json"

                total_bytes = sum(int(layer.get("size") or 0) for layer in layers)
                downloaded_bytes = 0
                start_ts = time.monotonic()

                # Write docker-load compliant tar.gz incrementally
                layer_tar_paths: list[str] = []
                with part_file.open("wb") as raw_fh:
                    with gzip.GzipFile(fileobj=raw_fh, mode="wb") as gz_fh:
                        with tarfile.open(fileobj=gz_fh, mode="w") as tar:
                            cfg_info = tarfile.TarInfo(name=config_filename)
                            cfg_info.size = len(config_bytes)
                            tar.addfile(cfg_info, io.BytesIO(config_bytes))

                            for idx, layer in enumerate(layers):
                                if cancel_event and cancel_event.is_set():
                                    raise CancelledTransferError("OCI image pull cancelled")

                                digest = layer["digest"]
                                layer_hex = digest.split(":", 1)[-1]
                                layer_entry = f"{layer_hex}/layer.tar"
                                layer_tar_paths.append(layer_entry)

                                blob_url = f"{base_url}/v2/{parsed.repository}/blobs/{digest}"
                                tmp_layer = dest_archive.parent / f".tmp_{layer_hex}.tar"
                                try:
                                    await self._download_blob_to_file(
                                        client=client,
                                        url=blob_url,
                                        registry=parsed.registry,
                                        token_cache=token_cache,
                                        dest=tmp_layer,
                                        media_type=layer.get("mediaType", ""),
                                        cancel_event=cancel_event,
                                        on_chunk=lambda n, base=downloaded_bytes, layer_i=idx: self._emit_progress(
                                            progress_cb,
                                            base + n,
                                            total_bytes,
                                            start_ts,
                                            f"Pulling layer {layer_i + 1}/{len(layers)}",
                                        ),
                                    )
                                    downloaded_bytes += tmp_layer.stat().st_size
                                    tar.add(tmp_layer, arcname=layer_entry)
                                finally:
                                    if tmp_layer.exists():
                                        tmp_layer.unlink()

                            manifest_json = json.dumps(
                                [
                                    {
                                        "Config": config_filename,
                                        "RepoTags": [parsed.repo_tag],
                                        "Layers": layer_tar_paths,
                                    }
                                ]
                            ).encode("utf-8")
                            m_info = tarfile.TarInfo(name="manifest.json")
                            m_info.size = len(manifest_json)
                            tar.addfile(m_info, io.BytesIO(manifest_json))

                part_file.replace(dest_archive)
                return dest_archive
        except Exception:
            if part_file.exists():
                part_file.unlink()
            raise

    @staticmethod
    def _emit_progress(
        cb: OCIProgressCallback | None,
        done: int,
        total: int,
        start_ts: float,
        msg: str,
    ) -> None:
        if cb:
            elapsed = max(time.monotonic() - start_ts, 0.001)
            cb(done, total, done / elapsed, msg)

    async def _download_blob_to_file(
        self,
        *,
        client: httpx.AsyncClient,
        url: str,
        registry: str,
        token_cache: dict[str, str],
        dest: Path,
        media_type: str,
        cancel_event: asyncio.Event | None,
        on_chunk: Callable[[int], None],
    ) -> None:
        headers: dict[str, str] = {}
        if "token" in token_cache:
            headers["Authorization"] = f"Bearer {token_cache['token']}"

        async with client.stream("GET", url, headers=headers, follow_redirects=True) as resp:
            if resp.status_code == 401:
                # Refresh bearer token once if expired
                await self._auth_request(client, "HEAD", url, registry, token_cache=token_cache)
                if "token" in token_cache:
                    headers["Authorization"] = f"Bearer {token_cache['token']}"
                async with client.stream("GET", url, headers=headers, follow_redirects=True) as retry_resp:
                    retry_resp.raise_for_status()
                    await self._write_stream(retry_resp, dest, media_type, cancel_event, on_chunk)
                return
            resp.raise_for_status()
            await self._write_stream(resp, dest, media_type, cancel_event, on_chunk)

    @staticmethod
    async def _write_stream(
        resp: httpx.Response,
        dest: Path,
        media_type: str,
        cancel_event: asyncio.Event | None,
        on_chunk: Callable[[int], None],
    ) -> None:
        # Docker tar layers are typically gzip-compressed; docker load accepts uncompressed layer.tar
        is_gzip = "gzip" in media_type
        raw_gz_path = dest.with_suffix(".tar.gz") if is_gzip else dest
        written = 0
        with raw_gz_path.open("wb") as fh:
            async for chunk in resp.aiter_bytes(chunk_size=256 * 1024):
                if cancel_event and cancel_event.is_set():
                    raise CancelledTransferError("Layer download cancelled")
                fh.write(chunk)
                written += len(chunk)
                on_chunk(written)
        if is_gzip:
            with gzip.open(raw_gz_path, "rb") as gz_in, dest.open("wb") as tar_out:
                while buf := gz_in.read(256 * 1024):
                    tar_out.write(buf)
            raw_gz_path.unlink()


async def export_local_docker_image_if_matches(
    image_ref: str,
    target_platform: str,
    dest_archive: Path,
) -> bool:
    """Fallback: export an unpushed local Docker image if it exists and matches target_platform."""
    local = LocalExecutor()
    insp = await local.run(
        f"docker image inspect --format '{{{{.Os}}}}/{{{{.Architecture}}}}' {shlex.quote(image_ref)}",
        use_docker_privilege=False,
    )
    if not insp.ok:
        return False
    actual_plat = insp.stdout.strip().lower()
    if actual_plat != target_platform.lower():
        return False

    dest_archive.parent.mkdir(parents=True, exist_ok=True)
    part_file = dest_archive.with_suffix(".gz.part")
    save_res = await local.run(
        f"docker save {shlex.quote(image_ref)} | gzip -1 > {shlex.quote(str(part_file))}",
        timeout=1800.0,
    )
    if not save_res.ok:
        if part_file.exists():
            part_file.unlink()
        return False
    part_file.replace(dest_archive)
    return True


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()
