"""SQLAlchemy 2.0 Async ORM models for the 5-table PostgreSQL schema."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    """Declarative base for all Mars Rover ORM models."""


class AIModel(Base):
    """Registered AI model checkpoints (YOLO, CNN_BC, RL_PPO, RL_DQN)."""

    __tablename__ = "ai_models"
    __table_args__ = (
        Index(
            "uq_active_model_per_phase",
            "phase",
            unique=True,
            postgresql_where=text("is_active = true"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    phase: Mapped[str] = mapped_column(String(32), nullable=False)
    version: Mapped[str] = mapped_column(String(64), nullable=False)
    weights_path: Mapped[str] = mapped_column(String(512), nullable=False)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    sessions: Mapped[list["Session"]] = relationship(back_populates="active_model")


class Session(Base):
    """Tracked driving session metadata and summary statistics."""

    __tablename__ = "sessions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    mode: Mapped[str] = mapped_column(String(32), nullable=False)
    active_model_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ai_models.id", ondelete="SET NULL"),
        nullable=True,
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    total_distance_m: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    collision_estop_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    dataset_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    recorded_frames: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    active_model: Mapped[AIModel | None] = relationship(back_populates="sessions")
    telemetry_logs: Mapped[list["TelemetryLog"]] = relationship(
        back_populates="session", cascade="all, delete-orphan"
    )
    safety_events: Mapped[list["SafetyEvent"]] = relationship(back_populates="session")


class TelemetryLog(Base):
    """Downsampled 4 Hz rover telemetry time-series."""

    __tablename__ = "telemetry_logs"
    __table_args__ = (Index("ix_telemetry_session_time", "session_id", "recorded_at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    rover_ts_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    distance_cm: Mapped[float] = mapped_column(Float, nullable=False)
    left_ticks: Mapped[int] = mapped_column(BigInteger, nullable=False)
    right_ticks: Mapped[int] = mapped_column(BigInteger, nullable=False)
    left_tps: Mapped[float] = mapped_column(Float, nullable=False)
    right_tps: Mapped[float] = mapped_column(Float, nullable=False)
    emergency_stop: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    wifi_rssi: Mapped[int] = mapped_column(Integer, nullable=False)
    cmd_direction: Mapped[str] = mapped_column(String(16), nullable=False)
    cmd_speed: Mapped[int] = mapped_column(Integer, nullable=False)

    session: Mapped[Session] = relationship(back_populates="telemetry_logs")


class SafetyEvent(Base):
    """Audit log of safety transitions, failsafes, and mode changes."""

    __tablename__ = "safety_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="SET NULL"),
        nullable=True,
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)

    session: Mapped[Session | None] = relationship(back_populates="safety_events")


class SystemSetting(Base):
    """Persistent hot-reloadable runtime configuration parameters."""

    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value: Mapped[Any] = mapped_column(JSONB, nullable=False)
    description: Mapped[str | None] = mapped_column(String(512), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
