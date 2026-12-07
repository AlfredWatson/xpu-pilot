"""Unit tests for cross-arch OCI Registry puller, image fallback pipeline, and ModelScope downloader."""

from __future__ import annotations

import asyncio
import gzip
import hashlib
import io
import json
import tarfile
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import respx

from xpu_pilot.executors.base import CmdResult, ProgressCallback
from xpu_pilot.models_hub.downloader import HubDownloader
from xpu_pilot.oci.puller import OCIRegistryPuller, cache_archive_path, parse_image_ref
from xpu_pilot.pipelines.image_fallback import ImagePreparePolicy, ensure_image_on_host


def _make_layer_tgz(filename: str, content: bytes) -> tuple[bytes, str]:
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb") as gz:
        with tarfile.open(fileobj=gz, mode="w") as tf:
            ti = tarfile.TarInfo(name=filename)
            ti.size = len(content)
            tf.addfile(ti, io.BytesIO(content))
    raw = buf.getvalue()
    digest = "sha256:" + hashlib.sha256(raw).hexdigest()
    return raw, digest


class MockRemoteHostExecutor:
    """Simulated remote SSH executor tracking commands, uploads, and disk space."""

    def __init__(self, *, free_bytes: int, remote_pull_ok: bool = False) -> None:
        self.host_id = "remote-kylin-arm64"
        self.is_local = False
        self.free_bytes = free_bytes
        self.remote_pull_ok = remote_pull_ok
        self.commands: list[str] = []
        self.uploaded_files: dict[str, bytes] = {}

    async def run(
        self,
        cmd: str,
        *,
        timeout: float | None = 30.0,
        use_docker_privilege: bool = False,
    ) -> CmdResult:
        self.commands.append(cmd)
        if "docker image inspect" in cmd:
            return CmdResult(1, "", "No such image")
        if "docker pull" in cmd:
            return CmdResult(0, "Pulled\n", "") if self.remote_pull_ok else CmdResult(1, "", "network unreachable")
        if "docker load" in cmd:
            return CmdResult(0, "Loaded image: vllm/vllm-openai:v0.7.3\n", "")
        if "rm -f" in cmd:
            return CmdResult(0, "", "")
        return CmdResult(0, "", "")

    async def stream(self, cmd: str, *, use_docker_privilege: bool = False) -> AsyncIterator[str]:
        if False:
            yield ""

    async def disk_free_bytes(self, target_dir: str) -> int:
        return self.free_bytes

    async def upload_file_resumable(
        self,
        local_path: Path,
        remote_path: str,
        progress_cb: ProgressCallback | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> None:
        data = local_path.read_bytes()
        self.uploaded_files[remote_path] = data
        if progress_cb:
            progress_cb(len(data), len(data), 10_000_000.0)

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


def test_parse_image_ref_and_cache_path(tmp_path: Path) -> None:
    ref1 = parse_image_ref("vllm/vllm-openai:v0.7.3")
    assert ref1.registry == "docker.io"
    assert ref1.repository == "vllm/vllm-openai"
    assert ref1.tag == "v0.7.3"

    ref2 = parse_image_ref("quay.io/ascend/vllm-ascend:v0.7.3")
    assert ref2.registry == "quay.io"
    assert ref2.repository == "ascend/vllm-ascend"

    p_amd = cache_archive_path(tmp_path, "vllm/vllm-openai:v0.7.3", "linux/amd64")
    p_arm = cache_archive_path(tmp_path, "vllm/vllm-openai:v0.7.3", "linux/arm64")
    assert p_amd != p_arm
    assert p_amd.name.endswith("linux_amd64.tar.gz")
    assert p_arm.name.endswith("linux_arm64.tar.gz")


@respx.mock
async def test_cross_arch_oci_pull_and_fallback_pipeline(tmp_path: Path) -> None:
    cfg_bytes = json.dumps({"architecture": "arm64", "os": "linux"}).encode("utf-8")
    cfg_digest = "sha256:" + hashlib.sha256(cfg_bytes).hexdigest()
    layer_bytes, layer_digest = _make_layer_tgz("hello.txt", b"ascend-vllm-layer")

    arm_manifest_digest = "sha256:" + "a" * 64
    amd_manifest_digest = "sha256:" + "b" * 64

    index_payload = {
        "schemaVersion": 2,
        "mediaType": "application/vnd.oci.image.index.v1+json",
        "manifests": [
            {
                "digest": amd_manifest_digest,
                "platform": {"os": "linux", "architecture": "amd64"},
            },
            {
                "digest": arm_manifest_digest,
                "platform": {"os": "linux", "architecture": "arm64"},
            },
        ],
    }
    arm_manifest_payload = {
        "schemaVersion": 2,
        "config": {"digest": cfg_digest, "size": len(cfg_bytes)},
        "layers": [
            {
                "digest": layer_digest,
                "size": len(layer_bytes),
                "mediaType": "application/vnd.oci.image.layer.v1.tar+gzip",
            }
        ],
    }

    # First manifest request returns 401 -> Bearer token -> 200
    respx.get("https://registry-1.docker.io/v2/vllm/vllm-openai/manifests/v0.7.3").mock(
        side_effect=[
            httpx.Response(
                401,
                headers={"www-authenticate": 'Bearer realm="https://auth.docker.io/token",service="registry.docker.io",scope="repository:vllm/vllm-openai:pull"'},
            ),
            httpx.Response(200, json=index_payload),
        ]
    )
    respx.get("https://auth.docker.io/token").mock(return_value=httpx.Response(200, json={"token": "tok-123"}))
    respx.get(f"https://registry-1.docker.io/v2/vllm/vllm-openai/manifests/{arm_manifest_digest}").mock(
        return_value=httpx.Response(200, json=arm_manifest_payload)
    )
    respx.get(f"https://registry-1.docker.io/v2/vllm/vllm-openai/blobs/{cfg_digest}").mock(
        return_value=httpx.Response(200, content=cfg_bytes)
    )
    respx.get(f"https://registry-1.docker.io/v2/vllm/vllm-openai/blobs/{layer_digest}").mock(
        return_value=httpx.Response(200, content=layer_bytes)
    )

    puller = OCIRegistryPuller()
    images_dir = tmp_path / "resources" / "images"
    executor = MockRemoteHostExecutor(free_bytes=50 * 1024**3, remote_pull_ok=False)

    policy = ImagePreparePolicy(
        target_platform="linux/arm64",
        images_cache_dir=images_dir,
        remote_upload_dir="/data/tmp/images",
        remote_cleanup_archive=True,
        local_cleanup_archive=False,
    )

    res = await ensure_image_on_host(executor, "vllm/vllm-openai:v0.7.3", policy, puller)
    assert res["source"] == "local_fallback_upload"

    # Local cache should be retained (local_cleanup_archive=False) and valid docker-load tar.gz
    cached = Path(res["archive"])
    assert cached.is_file()
    with tarfile.open(cached, "r:gz") as tf:
        names = tf.getnames()
        assert "manifest.json" in names
        manifest_data = json.loads(tf.extractfile("manifest.json").read().decode("utf-8"))  # type: ignore[union-attr]
        assert manifest_data[0]["RepoTags"] == ["vllm/vllm-openai:v0.7.3"]

    # Remote load and remote cleanup should have run
    assert any("docker load -i /data/tmp/images/" in c for c in executor.commands)
    assert any("rm -f /data/tmp/images/" in c for c in executor.commands)

    # Insufficient remote disk space should abort before upload
    low_disk_exec = MockRemoteHostExecutor(free_bytes=10, remote_pull_ok=False)
    with pytest.raises(RuntimeError, match="Insufficient remote disk space"):
        await ensure_image_on_host(low_disk_exec, "vllm/vllm-openai:v0.7.3", policy, puller)


@respx.mock
async def test_modelscope_resumable_download(tmp_path: Path) -> None:
    respx.get("https://modelscope.cn/api/v1/models/Qwen/TinyTest/repo/files").mock(
        return_value=httpx.Response(
            200,
            json={
                "Data": {
                    "Files": [
                        {"Path": "config.json", "Size": 15, "Type": "blob"},
                    ]
                }
            },
        )
    )
    respx.get("https://modelscope.cn/api/v1/models/Qwen/TinyTest/repo").mock(
        return_value=httpx.Response(200, content=b'{"vocab": 1000}')
    )

    dl = HubDownloader()
    out = await dl.download_modelscope("Qwen/TinyTest", tmp_path / "TinyTest")
    assert (out / "config.json").read_bytes() == b'{"vocab": 1000}'
