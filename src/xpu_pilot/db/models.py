"""SQLAlchemy ORM models for hosts, image engine tags, managed containers, and tasks."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utc_now() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    """Declarative base for all SQLite tables."""


class HostRecord(Base):
    """Managed local or remote SSH host record and latest probe snapshot."""

    __tablename__ = "hosts"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    is_local: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    source: Mapped[str] = mapped_column(String(32), default="manual", nullable=False)  # local|ssh_config|manual

    # SSH connection fields (null for local host)
    ssh_host: Mapped[str | None] = mapped_column(String(255))
    ssh_port: Mapped[int] = mapped_column(Integer, default=22, nullable=False)
    ssh_user: Mapped[str | None] = mapped_column(String(128))
    ssh_identity_file: Mapped[str | None] = mapped_column(String(512))
    ssh_proxy_jump: Mapped[str | None] = mapped_column(String(255))
    ssh_password_encrypted: Mapped[str | None] = mapped_column(Text)
    ssh_passphrase_encrypted: Mapped[str | None] = mapped_column(Text)
    use_sudo_docker: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # Host-level overrides
    remote_image_upload_dir: Mapped[str | None] = mapped_column(String(512))
    remote_cleanup_image_archive: Mapped[bool | None] = mapped_column(Boolean)
    model_root_dirs_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    offline_mode: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # Latest probe snapshot JSON
    probe_snapshot_json: Mapped[str | None] = mapped_column(Text)
    last_probed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class ImageEngineTag(Base):
    """User-assigned inference engine classification for private/custom Docker images."""

    __tablename__ = "image_engine_tags"
    __table_args__ = (UniqueConstraint("host_id", "image_ref", name="uq_host_image_tag"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    host_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    image_ref: Mapped[str] = mapped_column(String(512), nullable=False)
    engine: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class ManagedContainer(Base):
    """Persisted record of a model container launched by xpu-pilot."""

    __tablename__ = "managed_containers"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # xpu-pilot instance UUID
    host_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    container_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    container_name: Mapped[str] = mapped_column(String(255), nullable=False)

    model_id: Mapped[str] = mapped_column(String(255), nullable=False)
    platform_key: Mapped[str] = mapped_column(String(128), nullable=False)
    profile_name: Mapped[str] = mapped_column(String(128), nullable=False)
    engine: Mapped[str] = mapped_column(String(64), nullable=False)
    image: Mapped[str] = mapped_column(String(512), nullable=False)

    device_ids_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    host_port: Mapped[int | None] = mapped_column(Integer)
    container_port: Mapped[int | None] = mapped_column(Integer)

    docker_run_cmd: Mapped[str] = mapped_column(Text, nullable=False)
    profile_snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)

    # Lifecycle & service readiness states
    container_status: Mapped[str] = mapped_column(String(64), default="created", nullable=False)
    service_status: Mapped[str] = mapped_column(
        String(64), default="starting", nullable=False
    )  # preparing|starting|loading|ready|stopped|error|removed
    last_health_detail: Mapped[str | None] = mapped_column(Text)
    archived_log_path: Mapped[str | None] = mapped_column(String(512))

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class TaskRecord(Base):
    """Persisted async pipeline task status (image pull/transfer/load, model download/sync)."""

    __tablename__ = "tasks"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_type: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    host_id: Mapped[str | None] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(
        String(32), default="pending", nullable=False
    )  # pending|running|succeeded|failed|cancelled
    stage: Mapped[str] = mapped_column(String(128), default="queued", nullable=False)
    progress_pct: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    speed_bps: Mapped[float | None] = mapped_column(Float)
    eta_seconds: Mapped[float | None] = mapped_column(Float)
    message: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    log_file: Mapped[str | None] = mapped_column(String(512))
    result_json: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )
