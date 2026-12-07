"""Tests for SecretBox, SecretRedactor, WorkspacePaths, and ~/.ssh/config parser."""

from __future__ import annotations

from pathlib import Path

from xpu_pilot.core.crypto import SecretBox
from xpu_pilot.core.logging import SecretRedactor
from xpu_pilot.core.paths import resolve_workspace
from xpu_pilot.ssh.config_parser import parse_ssh_config


def test_workspace_and_secret_box(tmp_path: Path) -> None:
    ws = resolve_workspace(tmp_path / "ws")
    assert ws.configs_dir.is_dir()
    assert ws.images_cache_dir.is_dir()
    assert ws.models_cache_dir.is_dir()
    assert ws.container_logs_dir.is_dir()

    box = SecretBox(ws.master_key_file)
    token = box.encrypt("super-secret-password")
    assert token is not None and token != "super-secret-password"
    assert box.decrypt(token) == "super-secret-password"
    assert box.encrypt(None) is None
    assert box.decrypt(None) is None


def test_secret_redactor() -> None:
    redactor = SecretRedactor()
    redactor.register("my-harbor-pass-99")
    msg = (
        "docker login -p my-harbor-pass-99 "
        "token=hf_abc123456 "
        "https://user:pass123@example.com/repo"
    )
    cleaned = redactor.redact(msg)
    assert "my-harbor-pass-99" not in cleaned
    assert "hf_abc123456" not in cleaned
    assert "pass123" not in cleaned


def test_parse_ssh_config_with_include_and_proxyjump(tmp_path: Path) -> None:
    ssh_dir = tmp_path / ".ssh"
    conf_d = ssh_dir / "config.d"
    conf_d.mkdir(parents=True)

    (conf_d / "ascend.conf").write_text(
        """
Host kylin-npu-01
    HostName 10.20.30.40
    Port 2222
    User ascend
    ProxyJump bastion-1
""",
        encoding="utf-8",
    )

    main_cfg = ssh_dir / "config"
    main_cfg.write_text(
        f"""
Include {conf_d}/*.conf

Host gpu-*
    User ubuntu
    IdentityFile ~/.ssh/id_ed25519

Host gpu-a100
    HostName 192.168.1.50

Host *
    Port 22
    User defaultuser
""",
        encoding="utf-8",
    )

    hosts = parse_ssh_config(main_cfg)
    by_alias = {h.alias: h for h in hosts}
    assert set(by_alias.keys()) == {"kylin-npu-01", "gpu-a100"}

    npu = by_alias["kylin-npu-01"]
    assert npu.hostname == "10.20.30.40"
    assert npu.port == 2222
    assert npu.user == "ascend"
    assert npu.proxy_jump == "bastion-1"

    gpu = by_alias["gpu-a100"]
    assert gpu.hostname == "192.168.1.50"
    assert gpu.user == "ubuntu"
    assert gpu.port == 22
    assert gpu.identity_file is not None and gpu.identity_file.endswith("id_ed25519")
