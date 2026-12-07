"""Pydantic schemas for Model -> Platform -> Launch Profiles YAML configuration."""

from __future__ import annotations

from pydantic import BaseModel, Field


class ModelSourceSpec(BaseModel):
    modelscope_repo: str | None = None
    huggingface_repo: str | None = None
    default_dir_name: str


class PlatformDefaults(BaseModel):
    engine: str = "vllm"
    image: str = ""
    container_model_path: str = "/models"
    shm_size: str | None = "16g"
    env: dict[str, str] = Field(default_factory=dict)
    volumes: list[str] = Field(default_factory=list)
    extra_docker_args: list[str] = Field(default_factory=list)


class LaunchProfile(BaseModel):
    description: str = ""
    engine: str | None = None
    image: str | None = None
    container_model_path: str | None = None
    shm_size: str | None = None
    device_ids: list[int] = Field(default_factory=list)
    host_port: int = 8000
    container_port: int = 8000
    health_path: str = "/health"
    models_path: str = "/v1/models"
    env: dict[str, str] = Field(default_factory=dict)
    volumes: list[str] = Field(default_factory=list)
    serve_args: list[str] = Field(default_factory=list)
    extra_docker_args: list[str] = Field(default_factory=list)
    command_override: list[str] | None = None


class PlatformTargetConfig(BaseModel):
    defaults: PlatformDefaults = Field(default_factory=PlatformDefaults)
    profiles: dict[str, LaunchProfile] = Field(default_factory=dict)


class ModelConfigFile(BaseModel):
    model_id: str
    display_name: str
    source: ModelSourceSpec
    platforms: dict[str, PlatformTargetConfig] = Field(default_factory=dict)


class ResolvedLaunchSpec(BaseModel):
    """Merged configuration for a specific (model, platform, profile) with optional runtime overrides."""

    model_id: str
    display_name: str
    platform_key: str
    profile_name: str
    engine: str
    image: str
    container_model_path: str
    shm_size: str | None = None
    device_ids: list[int] = Field(default_factory=list)
    host_port: int
    container_port: int
    health_path: str = "/health"
    models_path: str = "/v1/models"
    env: dict[str, str] = Field(default_factory=dict)
    volumes: list[str] = Field(default_factory=list)
    serve_args: list[str] = Field(default_factory=list)
    extra_docker_args: list[str] = Field(default_factory=list)
    command_override: list[str] | None = None
    source: ModelSourceSpec
