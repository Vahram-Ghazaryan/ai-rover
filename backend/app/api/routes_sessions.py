"""REST API routes for driving sessions, telemetry replay, and dataset deletion."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.core.state import RoverState
from app.db.repositories import (
    TelemetryBatchWriter,
    delete_db_session,
    get_db_session,
    get_db_session_telemetry,
    list_db_sessions,
    start_db_session,
    stop_db_session,
)
from app.recorder.dataset_logger import DatasetLogger, compute_dataset_summary

router = APIRouter(prefix="/api/sessions", tags=["sessions"])


class StartSessionRequest(BaseModel):
    name: str = Field(default="Virtual Rover Run", min_length=1, max_length=255)
    mode: str | None = None
    active_model_id: uuid.UUID | None = None
    notes: str | None = None
    enable_recorder: bool = False


def _serialize_session(row: Any) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "name": row.name,
        "mode": row.mode,
        "active_model_id": str(row.active_model_id) if row.active_model_id else None,
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "ended_at": row.ended_at.isoformat() if row.ended_at else None,
        "total_distance_m": round(float(row.total_distance_m), 4),
        "collision_estop_count": int(row.collision_estop_count),
        "dataset_path": row.dataset_path,
        "recorded_frames": int(row.recorded_frames),
        "notes": row.notes,
    }


@router.get("")
async def get_sessions(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    """List recorded driving sessions (newest first)."""
    sf = request.app.state.db_session_factory
    rows, total = await list_db_sessions(sf, limit=limit, offset=offset)
    return {
        "items": [_serialize_session(r) for r in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.post("/start", status_code=201)
async def start_session(request: Request, body: StartSessionRequest) -> dict[str, Any]:
    """Start a new tracked driving session (and optionally DatasetLogger)."""
    sf = request.app.state.db_session_factory
    state: RoverState = request.app.state.rover_state
    writer: TelemetryBatchWriter = request.app.state.telemetry_writer
    recorder: DatasetLogger = request.app.state.dataset_logger

    mode = body.mode or state.mode
    row = await start_db_session(
        sf,
        name=body.name,
        mode=mode,
        active_model_id=body.active_model_id,
        notes=body.notes,
    )
    state.reset_session()
    state.set_session(session_id=row.id, name=row.name, recorder_enabled=False)
    writer.reset_distance_tracking(row.id)

    if body.enable_recorder:
        await recorder.start_recording(session_id=row.id, session_tag=row.name)
        refreshed = await get_db_session(sf, row.id)
        if refreshed is not None:
            row = refreshed

    return _serialize_session(row)


@router.post("/{session_id}/stop")
async def stop_session(request: Request, session_id: uuid.UUID) -> dict[str, Any]:
    """Stop an active driving session, flush telemetry, and finalize metrics."""
    sf = request.app.state.db_session_factory
    state: RoverState = request.app.state.rover_state
    writer: TelemetryBatchWriter = request.app.state.telemetry_writer
    recorder: DatasetLogger = request.app.state.dataset_logger

    existing = await get_db_session(sf, session_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="Session not found")

    session_info = state.get_session_info()
    recorded_frames: int | None = None
    total_distance_m: float | None = None

    if session_info.session_id == session_id:
        if recorder.is_recording:
            recorded_frames = await recorder.stop_recording()
        else:
            recorded_frames = session_info.recorded_frames
        writer.sample_once()
        await writer.flush()
        total_distance_m = writer.total_distance_m
        state.reset_session()
        writer.reset_distance_tracking(None)

    updated = await stop_db_session(
        sf,
        session_id=session_id,
        total_distance_m=total_distance_m,
        recorded_frames=recorded_frames,
    )
    assert updated is not None
    return _serialize_session(updated)


@router.get("/{session_id}/telemetry")
async def get_session_telemetry(request: Request, session_id: uuid.UUID) -> dict[str, Any]:
    """Fetch telemetry time-series, safety events, and dataset summary for a session."""
    sf = request.app.state.db_session_factory
    session_row = await get_db_session(sf, session_id)
    if session_row is None:
        raise HTTPException(status_code=404, detail="Session not found")

    telemetry_rows, event_rows = await get_db_session_telemetry(sf, session_id)
    dataset_summary = (
        compute_dataset_summary(session_row.dataset_path)
        if session_row.dataset_path
        else None
    )

    return {
        "session": _serialize_session(session_row),
        "telemetry": [
            {
                "id": t.id,
                "recorded_at": t.recorded_at.isoformat(),
                "rover_ts_ms": t.rover_ts_ms,
                "distance_cm": t.distance_cm,
                "left_ticks": t.left_ticks,
                "right_ticks": t.right_ticks,
                "left_tps": t.left_tps,
                "right_tps": t.right_tps,
                "emergency_stop": t.emergency_stop,
                "wifi_rssi": t.wifi_rssi,
                "cmd_direction": t.cmd_direction,
                "cmd_speed": t.cmd_speed,
            }
            for t in telemetry_rows
        ],
        "safety_events": [
            {
                "id": e.id,
                "occurred_at": e.occurred_at.isoformat(),
                "event_type": e.event_type,
                "severity": e.severity,
                "details": e.details,
            }
            for e in event_rows
        ],
        "dataset_summary": dataset_summary,
    }


@router.delete("/{session_id}")
async def delete_session(
    request: Request,
    session_id: uuid.UUID,
    delete_files: bool = Query(default=False),
) -> dict[str, Any]:
    """Delete a driving session and optionally its dataset directory on disk."""
    sf = request.app.state.db_session_factory
    deleted = await delete_db_session(sf, session_id=session_id, delete_files=delete_files)
    if not deleted:
        raise HTTPException(status_code=404, detail="Session not found")
    return {"deleted": True, "id": str(session_id), "delete_files": delete_files}
