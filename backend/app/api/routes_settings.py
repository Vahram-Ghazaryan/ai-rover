"""REST API routes for reading and live-tuning system_settings."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app.api.dashboard_ws import DashboardBroadcaster
from app.core.state import RoverState
from app.db.repositories import get_all_db_settings, patch_db_settings

router = APIRouter(prefix="/api/settings", tags=["settings"])

ALLOWED_SETTING_KEYS = frozenset(
    {
        "safe_stop_cm",
        "caution_cm",
        "default_cruise_speed",
        "yolo_conf",
        "pid_kp",
        "pid_ki",
    }
)


class PatchSettingsRequest(BaseModel):
    safe_stop_cm: float | None = None
    caution_cm: float | None = None
    default_cruise_speed: int | None = None
    yolo_conf: float | None = None
    pid_kp: float | None = None
    pid_ki: float | None = None


@router.get("")
async def get_settings_endpoint(request: Request) -> dict[str, Any]:
    """Return all system_settings rows and current in-memory runtime values."""
    sf = request.app.state.db_session_factory
    state: RoverState = request.app.state.rover_state
    rows = await get_all_db_settings(sf)
    values = state.get_runtime_params()
    for r in rows:
        values[r.key] = r.value
    return {
        "values": values,
        "items": [
            {
                "key": r.key,
                "value": r.value,
                "description": r.description,
                "updated_at": r.updated_at.isoformat() if r.updated_at else None,
            }
            for r in rows
        ],
    }


@router.patch("")
async def patch_settings_endpoint(
    request: Request, body: PatchSettingsRequest
) -> dict[str, Any]:
    """Persist setting changes to PostgreSQL, hot-reload RoverState, and broadcast."""
    updates = {
        k: v for k, v in body.model_dump(exclude_none=True).items() if k in ALLOWED_SETTING_KEYS
    }
    if not updates:
        raise HTTPException(status_code=422, detail="No valid setting fields provided")

    sf = request.app.state.db_session_factory
    state: RoverState = request.app.state.rover_state
    broadcaster: DashboardBroadcaster = request.app.state.dashboard_broadcaster

    rows = await patch_db_settings(sf, updates)
    state.update_runtime_params(updates)

    if "pid_kp" in updates or "pid_ki" in updates:
        rover_ws = getattr(request.app.state, "rover_ws", None)
        if rover_ws is not None:
            await rover_ws.send_config(
                pid_kp=updates.get("pid_kp"),
                pid_ki=updates.get("pid_ki"),
            )

    await broadcaster.broadcast_event(
        {"type": "settings_updated", "values": state.get_runtime_params()}
    )

    return {
        "values": state.get_runtime_params(),
        "items": [
            {
                "key": r.key,
                "value": r.value,
                "description": r.description,
                "updated_at": r.updated_at.isoformat() if r.updated_at else None,
            }
            for r in rows
        ],
    }
