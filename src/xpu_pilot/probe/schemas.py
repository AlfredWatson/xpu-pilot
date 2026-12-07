"""Pydantic schemas for host system, XPU devices, and Docker environment probe snapshots."""

from __future__ import annotations

from pydantic import BaseModel, Field


class DiskPartitionInfo(BaseModel):
    mount_point: str
    total_bytes: int
    free_bytes: int


class SystemInfo(BaseModel):
    os_family: str  # linux | kylin | macos | windows
    distro_name: str
    distro_version: str = ""
    kernel: str = ""
    arch: str  # x86_64 | arm64 | etc.
    oci_platform: str  # linux/amd64 | linux/arm64
    cpu_cores: int = 0
    memory_total_bytes: int = 0
    memory_available_bytes: int = 0
    disks: list[DiskPartitionInfo] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class XPUDeviceInfo(BaseModel):
    vendor: str  # nvidia | ascend | ...
    index: int
    name: str
    memory_total_mb: int = 0
    memory_used_mb: int = 0
    utilization_pct: float | None = None
    driver_version: str = ""
    extra: dict[str, str] = Field(default_factory=dict)


class XPUVendorSummary(BaseModel):
    vendor: str
    available: bool
    driver_version: str = ""
    runtime_ready: bool = False
    runtime_name: str = ""
    devices: list[XPUDeviceInfo] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class DockerImageInfo(BaseModel):
    repository: str
    tag: str
    image_id: str
    full_ref: str
    size: str = ""
    created: str = ""
    detected_engine: str | None = None
    manual_engine: str | None = None

    @property
    def effective_engine(self) -> str | None:
        return self.manual_engine or self.detected_engine


class ExistingContainerOccupancy(BaseModel):
    container_id: str
    name: str
    image: str
    status: str
    ports: list[int] = Field(default_factory=list)
    managed_by_xpu_pilot: bool = False
    device_hint: str = ""


class DockerEnvironmentInfo(BaseModel):
    installed: bool = False
    daemon_running: bool = False
    version: str = ""
    server_os: str = ""
    server_arch: str = ""
    oci_platform: str = ""
    runtimes: list[str] = Field(default_factory=list)
    requires_sudo: bool = False
    images: list[DockerImageInfo] = Field(default_factory=list)
    running_containers: list[ExistingContainerOccupancy] = Field(default_factory=list)
    error: str | None = None


class HostProbeSnapshot(BaseModel):
    host_id: str
    system: SystemInfo
    xpu_summaries: list[XPUVendorSummary] = Field(default_factory=list)
    docker: DockerEnvironmentInfo = Field(default_factory=DockerEnvironmentInfo)
