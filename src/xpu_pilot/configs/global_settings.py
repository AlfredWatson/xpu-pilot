"""Global settings management backed by ./configs/settings.yaml."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field
from ruamel.yaml import YAML

from xpu_pilot.core.crypto import SecretBox
from xpu_pilot.core.logging import get_redactor


class RegistryAuthConfig(BaseModel):
    """Credentials for a private OCI / Docker registry (e.g. Harbor)."""

    registry: str
    username: str
    password_encrypted: str | None = None
    insecure: bool = False


class GlobalSettings(BaseModel):
    """Global runtime settings persisted in ./configs/settings.yaml."""

    resources_dir: str = "./resources"
    default_remote_image_upload_dir: str = "/tmp/xpu-pilot/images"
    remote_cleanup_image_archive: bool = True
    local_cleanup_image_archive: bool = False
    default_model_root_dirs: list[str] = Field(default_factory=lambda: ["/data/models", "~/models"])
    proxy_url: str | None = None
    registry_mirrors: dict[str, str] = Field(default_factory=dict)
    registry_auths: list[RegistryAuthConfig] = Field(default_factory=list)
    hf_endpoint: str = "https://huggingface.co"
    hf_token_encrypted: str | None = None
    modelscope_endpoint: str = "https://modelscope.cn"
    modelscope_token_encrypted: str | None = None
    web_access_token_encrypted: str | None = None
    monitor_fast_interval_sec: float = Field(default=3.0, ge=1.0)
    monitor_medium_interval_sec: float = Field(default=10.0, ge=3.0)
    monitor_slow_interval_sec: float = Field(default=90.0, ge=15.0)
    engine_image_rules: dict[str, list[str]] = Field(
        default_factory=lambda: {
            "vllm-ascend": ["vllm-ascend", "vllm_ascend"],
            "vllm": ["vllm/vllm", "vllm-openai", "vllm"],
            "sglang": ["sglang"],
            "mindie": ["mindie"],
            "llama.cpp": ["llama.cpp", "llama-cpp", "llamacpp"],
            "xinference": ["xinference"],
        }
    )


_DEFAULT_SETTINGS_COMMENT = """# XPU-Pilot Global Settings
# Edited either directly here or via the Web UI Settings page.
"""


class GlobalSettingsManager:
    """Load, save, and update GlobalSettings with comment preservation and secret redaction."""

    def __init__(self, settings_file: Path, secret_box: SecretBox) -> None:
        self._file = settings_file
        self._secret_box = secret_box
        self._yaml = YAML()
        self._yaml.preserve_quotes = True
        self._yaml.indent(mapping=2, sequence=4, offset=2)

    def load(self) -> GlobalSettings:
        """Load settings from disk, creating default settings.yaml if missing."""
        if not self._file.exists():
            default = GlobalSettings()
            self.save(default)
            return default
        with self._file.open("r", encoding="utf-8") as fh:
            raw: dict[str, Any] = self._yaml.load(fh) or {}
        settings = GlobalSettings.model_validate(raw)
        self._register_secrets(settings)
        return settings

    def save(self, settings: GlobalSettings) -> None:
        """Persist GlobalSettings to settings.yaml."""
        self._file.parent.mkdir(parents=True, exist_ok=True)
        payload = settings.model_dump(mode="json")
        with self._file.open("w", encoding="utf-8") as fh:
            fh.write(_DEFAULT_SETTINGS_COMMENT)
            self._yaml.dump(payload, fh)
        self._register_secrets(settings)

    def _register_secrets(self, settings: GlobalSettings) -> None:
        redactor = get_redactor()
        for auth in settings.registry_auths:
            if auth.password_encrypted:
                try:
                    redactor.register(self._secret_box.decrypt(auth.password_encrypted))
                except ValueError:
                    pass
        for enc in (
            settings.hf_token_encrypted,
            settings.modelscope_token_encrypted,
            settings.web_access_token_encrypted,
        ):
            if enc:
                try:
                    redactor.register(self._secret_box.decrypt(enc))
                except ValueError:
                    pass

    def get_decrypted_hf_token(self, settings: GlobalSettings) -> str | None:
        return self._secret_box.decrypt(settings.hf_token_encrypted)

    def get_decrypted_ms_token(self, settings: GlobalSettings) -> str | None:
        return self._secret_box.decrypt(settings.modelscope_token_encrypted)

    def get_decrypted_web_token(self, settings: GlobalSettings) -> str | None:
        return self._secret_box.decrypt(settings.web_access_token_encrypted)

    def get_registry_password(self, auth: RegistryAuthConfig) -> str | None:
        return self._secret_box.decrypt(auth.password_encrypted)
