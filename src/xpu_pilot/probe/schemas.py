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
    memory_utilization_pct: float | None = None
    temperature_c: float | None = None
    power_draw_w: float | None = None
    power_limit_w: float | None = None
    fan_speed_pct: float | None = None
    health: str = ""
    driver_version: str = ""
    extra: dict[str, str] = Field(default_factory=dict)


class XPUProcessInfo(BaseModel):
    vendor: str
    device_index: int
    pid: int
    user: str = ""
    process_name: str = ""
    memory_used_mb: int = 0
    elapsed_seconds: int = 0
    elapsed_str: str = ""
    command: str = ""
    container_hint: str = ""


class HostResourceTelemetry(BaseModel):
    cpu_usage_pct: float | None = None
    cpu_cores: int = 0
    load_1m: float | None = None
    load_5m: float | None = None
    load_15m: float | None = None
    memory_total_bytes: int = 0
    memory_used_bytes: int = 0
    memory_available_bytes: int = 0
    memory_cached_bytes: int = 0
    swap_total_bytes: int = 0
    swap_used_bytes: int = 0
    net_rx_bps: float | None = None
    net_tx_bps: float | None = None
    uptime_seconds: int = 0
    running_containers_count: int | None = None


class StorageMountInfo(BaseModel):
    mount_point: str
    device: str = ""
    fs_type: str = ""
    is_network: bool = False
    total_bytes: int = 0
    used_bytes: int = 0
    free_bytes: int = 0
    usage_pct: float = 0.0
    status: str = "ok"  # ok | timeout | error
    role_tags: list[str] = Field(default_factory=list)
    error: str | None = None


class SSHSessionInfo(BaseModel):
    user: str
    tty: str = ""
    from_host: str = ""
    login_at: str = ""


class ActiveTunnelSummary(BaseModel):
    tunnel_id: str
    instance_id: str
    local_port: int
    remote_port: int


class SSHConnectionTelemetry(BaseModel):
    is_local: bool = False
    connected: bool = True
    rtt_ms: float | None = None
    ssh_host: str = ""
    ssh_port: int = 22
    ssh_user: str = ""
    proxy_jump: str = ""
    active_sessions: list[SSHSessionInfo] = Field(default_factory=list)
    active_tunnels: list[ActiveTunnelSummary] = Field(default_factory=list)
    error: str | None = None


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


class FastTelemetryPayload(BaseModel):
    xpu_summaries: list[XPUVendorSummary] = Field(default_factory=list)
    xpu_processes: list[XPUProcessInfo] = Field(default_factory=list)


class MediumTelemetryPayload(BaseModel):
    host_resources: HostResourceTelemetry = Field(default_factory=HostResourceTelemetry)
    ssh: SSHConnectionTelemetry = Field(default_factory=SSHConnectionTelemetry)


class SlowTelemetryPayload(BaseModel):
    storage_mounts: list[StorageMountInfo] = Field(default_factory=list)


class HostTelemetrySnapshot(BaseModel):
    host_id: str
    os_family: str = "linux"
    xpu_summaries: list[XPUVendorSummary] = Field(default_factory=list)
    xpu_processes: list[XPUProcessInfo] = Field(default_factory=list)
    host_resources: HostResourceTelemetry = Field(default_factory=HostResourceTelemetry)
    ssh: SSHConnectionTelemetry = Field(default_factory=SSHConnectionTelemetry)
    storage_mounts: list[StorageMountInfo] = Field(default_factory=list)
    fast_updated_at: str | None = None
    medium_updated_at: str | None = None
    slow_updated_at: str | None = None
    errors: dict[str, str] = Field(default_factory=dict)
