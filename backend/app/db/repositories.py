"""Async database repositories, 4 Hz TelemetryBatchWriter, and SafetyEventLogger."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
import shutil
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import BACKEND_DIR
from app.core.state import RoverState
from app.db.models import AIModel, SafetyEvent, Session, SystemSetting, TelemetryLog

logger = logging.getLogger(__name__)

WHEEL_DIAMETER_M = 0.065
ENCODER_SLOTS_PER_REV = 20
METERS_PER_TICK = (math.pi * WHEEL_DIAMETER_M) / ENCODER_SLOTS_PER_REV

VALID_PHASES = frozenset({"YOLO", "CNN_BC", "RL_PPO", "RL_DQN"})


def _resolve_dataset_dir(dataset_path: str) -> Path:
    p = Path(dataset_path)
    if p.is_absolute():
        return p
    return (BACKEND_DIR / p).resolve()


async def start_db_session(
    session_factory: async_sessionmaker[AsyncSession],
    name: str,
    mode: str,
    active_model_id: uuid.UUID | None = None,
    dataset_path: str | None = None,
    notes: str | None = None,
) -> Session:
    """Create and persist a new driving Session row."""
    async with session_factory() as db:
        row = Session(
            id=uuid.uuid4(),
            name=name,
            mode=mode,
            active_model_id=active_model_id,
            dataset_path=dataset_path,
            notes=notes,
        )
        db.add(row)
        await db.commit()
        await db.refresh(row)
        return row


async def stop_db_session(
    session_factory: async_sessionmaker[AsyncSession],
    session_id: uuid.UUID,
    total_distance_m: float | None = None,
    recorded_frames: int | None = None,
) -> Session | None:
    """Finalize an active Session row with ended_at, distance, and frame count."""
    async with session_factory() as db:
        row = await db.get(Session, session_id)
        if row is None:
            return None
        row.ended_at = datetime.now(UTC)
        if total_distance_m is not None:
            row.total_distance_m = round(float(total_distance_m), 4)
        if recorded_frames is not None:
            row.recorded_frames = int(recorded_frames)
        await db.commit()
        await db.refresh(row)
        return row


async def update_db_session_recording(
    session_factory: async_sessionmaker[AsyncSession],
    session_id: uuid.UUID,
    dataset_path: str | None = None,
    recorded_frames: int | None = None,
) -> None:
    """Update dataset_path and/or recorded_frames on an active Session row."""
    values: dict[str, Any] = {}
    if dataset_path is not None:
        values["dataset_path"] = dataset_path
    if recorded_frames is not None:
        values["recorded_frames"] = int(recorded_frames)
    if not values:
        return
    async with session_factory() as db:
        await db.execute(update(Session).where(Session.id == session_id).values(**values))
        await db.commit()


async def list_db_sessions(
    session_factory: async_sessionmaker[AsyncSession],
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Session], int]:
    """Return paginated sessions ordered newest-first plus total count."""
    async with session_factory() as db:
        total = int((await db.execute(select(func.count()).select_from(Session))).scalar_one())
        stmt = (
            select(Session)
            .order_by(Session.started_at.desc())
            .limit(max(1, min(200, limit)))
            .offset(max(0, offset))
        )
        rows = list((await db.execute(stmt)).scalars().all())
        return rows, total


async def get_db_session(
    session_factory: async_sessionmaker[AsyncSession],
    session_id: uuid.UUID,
) -> Session | None:
    async with session_factory() as db:
        return await db.get(Session, session_id)


async def get_db_session_telemetry(
    session_factory: async_sessionmaker[AsyncSession],
    session_id: uuid.UUID,
    limit: int = 10000,
) -> tuple[list[TelemetryLog], list[SafetyEvent]]:
    """Fetch time-ordered telemetry_logs and safety_events for a session."""
    async with session_factory() as db:
        t_stmt = (
            select(TelemetryLog)
            .where(TelemetryLog.session_id == session_id)
            .order_by(TelemetryLog.recorded_at.asc(), TelemetryLog.id.asc())
            .limit(limit)
        )
        s_stmt = (
            select(SafetyEvent)
            .where(SafetyEvent.session_id == session_id)
            .order_by(SafetyEvent.occurred_at.asc(), SafetyEvent.id.asc())
        )
        telemetry = list((await db.execute(t_stmt)).scalars().all())
        events = list((await db.execute(s_stmt)).scalars().all())
        return telemetry, events


async def delete_db_session(
    session_factory: async_sessionmaker[AsyncSession],
    session_id: uuid.UUID,
    delete_files: bool = False,
) -> bool:
    """Delete a Session (cascading telemetry_logs) and optionally remove dataset files."""
    async with session_factory() as db:
        row = await db.get(Session, session_id)
        if row is None:
            return False
        dataset_path = row.dataset_path
        await db.delete(row)
        await db.commit()

    if delete_files and dataset_path:
        target = _resolve_dataset_dir(dataset_path)
        if target.exists() and target.is_dir():
            await asyncio.to_thread(shutil.rmtree, target, True)
    return True


async def list_db_models(
    session_factory: async_sessionmaker[AsyncSession],
) -> list[AIModel]:
    async with session_factory() as db:
        stmt = select(AIModel).order_by(AIModel.phase.asc(), AIModel.created_at.desc())
        return list((await db.execute(stmt)).scalars().all())


async def create_db_model(
    session_factory: async_sessionmaker[AsyncSession],
    name: str,
    phase: str,
    version: str,
    weights_path: str,
    metrics: dict[str, Any] | None = None,
) -> AIModel:
    if phase not in VALID_PHASES:
        raise ValueError(f"Invalid model phase: {phase}")
    async with session_factory() as db:
        row = AIModel(
            id=uuid.uuid4(),
            name=name,
            phase=phase,
            version=version,
            weights_path=weights_path,
            metrics=metrics or {},
            is_active=False,
        )
        db.add(row)
        await db.commit()
        await db.refresh(row)
        return row


async def activate_db_model(
    session_factory: async_sessionmaker[AsyncSession],
    model_id: uuid.UUID,
) -> AIModel | None:
    """Atomically deactivate sibling models in the same phase and activate model_id."""
    async with session_factory() as db:
        target = await db.get(AIModel, model_id)
        if target is None:
            return None
        await db.execute(
            update(AIModel).where(AIModel.phase == target.phase).values(is_active=False)
        )
        target.is_active = True
        await db.commit()
        await db.refresh(target)
        return target


async def get_all_db_settings(
    session_factory: async_sessionmaker[AsyncSession],
) -> list[SystemSetting]:
    async with session_factory() as db:
        stmt = select(SystemSetting).order_by(SystemSetting.key.asc())
        return list((await db.execute(stmt)).scalars().all())


async def patch_db_settings(
    session_factory: async_sessionmaker[AsyncSession],
    updates: dict[str, Any],
) -> list[SystemSetting]:
    """Persist runtime setting updates to system_settings and return updated rows."""
    async with session_factory() as db:
        now = datetime.now(UTC)
        for key, value in updates.items():
            existing = await db.get(SystemSetting, key)
            if existing is not None:
                existing.value = value
                existing.updated_at = now
            else:
                db.add(SystemSetting(key=key, value=value, updated_at=now))
        await db.commit()
        stmt = select(SystemSetting).order_by(SystemSetting.key.asc())
        return list((await db.execute(stmt)).scalars().all())


class SafetyEventLogger:
    """Immediately persists safety_events and increments collision_estop_count."""

    def __init__(
        self,
        state: RoverState,
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        self.state = state
        self.session_factory = session_factory

    async def log_event(
        self,
        event_type: str,
        severity: str = "INFO",
        details: dict[str, Any] | None = None,
        session_id: uuid.UUID | None = None,
    ) -> SafetyEvent:
        """Insert a SafetyEvent row and increment collision_estop_count on E-Stops."""
        active_session_id = session_id or self.state.get_session_info().session_id
        payload = details or {}
        async with self.session_factory() as db:
            event = SafetyEvent(
                session_id=active_session_id,
                event_type=event_type,
                severity=severity,
                details=payload,
            )
            db.add(event)
            if event_type == "EMERGENCY_STOP" and active_session_id is not None:
                await db.execute(
                    update(Session)
                    .where(Session.id == active_session_id)
                    .values(collision_estop_count=Session.collision_estop_count + 1)
                )
            await db.commit()
            await db.refresh(event)
            return event


class TelemetryBatchWriter:
    """Samples RoverState telemetry at 4 Hz and flushes bulk INSERTs every 1.0 s."""

    def __init__(
        self,
        state: RoverState,
        session_factory: async_sessionmaker[AsyncSession],
        sample_hz: int = 4,
        flush_interval_s: float = 1.0,
    ) -> None:
        self.state = state
        self.session_factory = session_factory
        self.sample_hz = max(1, sample_hz)
        self.flush_interval_s = max(0.1, flush_interval_s)

        self._buffer: list[dict[str, Any]] = []
        self._running = False
        self._sample_task: asyncio.Task[None] | None = None
        self._flush_task: asyncio.Task[None] | None = None

        # Distance tracking per session
        self._tracked_session_id: uuid.UUID | None = None
        self._last_left_ticks: int | None = None
        self._last_right_ticks: int | None = None
        self._total_distance_m: float = 0.0

    @property
    def total_distance_m(self) -> float:
        return self._total_distance_m

    def reset_distance_tracking(self, session_id: uuid.UUID | None = None) -> None:
        self._tracked_session_id = session_id
        self._last_left_ticks = None
        self._last_right_ticks = None
        self._total_distance_m = 0.0

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._sample_task = asyncio.create_task(self._sample_loop(), name="telemetry_sampler")
        self._flush_task = asyncio.create_task(self._flush_loop(), name="telemetry_flusher")

    async def stop(self) -> None:
        self._running = False
        for task in (self._sample_task, self._flush_task):
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
        self._sample_task = None
        self._flush_task = None
        await self.flush()

    def sample_once(self) -> bool:
        """Sample current RoverState into the in-memory buffer (< 1 ms, non-blocking)."""
        session_info = self.state.get_session_info()
        if session_info.session_id is None:
            return False

        if self._tracked_session_id != session_info.session_id:
            self.reset_distance_tracking(session_info.session_id)

        telemetry = self.state.get_telemetry()
        cmd = self.state.get_last_command()

        if self._last_left_ticks is not None and self._last_right_ticks is not None:
            dl = max(0, telemetry.left_ticks - self._last_left_ticks)
            dr = max(0, telemetry.right_ticks - self._last_right_ticks)
            self._total_distance_m += ((dl + dr) / 2.0) * METERS_PER_TICK
        self._last_left_ticks = telemetry.left_ticks
        self._last_right_ticks = telemetry.right_ticks

        self._buffer.append(
            {
                "session_id": session_info.session_id,
                "recorded_at": datetime.now(UTC),
                "rover_ts_ms": telemetry.ts_ms,
                "distance_cm": telemetry.distance_cm,
                "left_ticks": telemetry.left_ticks,
                "right_ticks": telemetry.right_ticks,
                "left_tps": telemetry.left_tps,
                "right_tps": telemetry.right_tps,
                "emergency_stop": telemetry.emergency_stop,
                "wifi_rssi": telemetry.wifi_rssi,
                "cmd_direction": str(cmd.get("direction", "stop"))[:16],
                "cmd_speed": int(cmd.get("speed", 0)),
            }
        )
        return True

    async def flush(self) -> int:
        """Flush buffered telemetry rows to PostgreSQL in a single bulk INSERT."""
        if not self._buffer:
            return 0
        batch, self._buffer = self._buffer, []
        try:
            async with self.session_factory() as db:
                await db.execute(insert(TelemetryLog), batch)
                await db.commit()
            return len(batch)
        except Exception as exc:
            logger.warning("TelemetryBatchWriter flush failed (%d rows): %s", len(batch), exc)
            return 0

    async def _sample_loop(self) -> None:
        interval = 1.0 / self.sample_hz
        while self._running:
            self.sample_once()
            await asyncio.sleep(interval)

    async def _flush_loop(self) -> None:
        while self._running:
            await asyncio.sleep(self.flush_interval_s)
            await self.flush()
