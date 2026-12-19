"""REST API routes for the AI Model Registry and live weight hot-swapping."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.db.repositories import (
    VALID_PHASES,
    activate_db_model,
    create_db_model,
    list_db_models,
)
from app.vision.detector import resolve_weights_path

router = APIRouter(prefix="/api/models", tags=["models"])


class CreateModelRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    phase: str
    version: str = Field(default="1.0", min_length=1, max_length=64)
    weights_path: str = Field(min_length=1, max_length=512)
    metrics: dict[str, Any] = Field(default_factory=dict)


def _serialize_model(row: Any) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "name": row.name,
        "phase": row.phase,
        "version": row.version,
        "weights_path": row.weights_path,
        "metrics": row.metrics,
        "is_active": bool(row.is_active),
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


@router.get("")
async def get_models(request: Request) -> dict[str, Any]:
    """List all registered AI model checkpoints across phases."""
    sf = request.app.state.db_session_factory
    rows = await list_db_models(sf)
    return {"items": [_serialize_model(r) for r in rows]}


@router.post("", status_code=201)
async def register_model(request: Request, body: CreateModelRequest) -> dict[str, Any]:
    """Register a new AI model checkpoint in PostgreSQL."""
    if body.phase not in VALID_PHASES:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid phase '{body.phase}'. Expected one of {sorted(VALID_PHASES)}",
        )
    sf = request.app.state.db_session_factory
    row = await create_db_model(
        sf,
        name=body.name,
        phase=body.phase,
        version=body.version,
        weights_path=body.weights_path,
        metrics=body.metrics,
    )
    return _serialize_model(row)


@router.post("/{model_id}/activate")
async def activate_model(request: Request, model_id: uuid.UUID) -> dict[str, Any]:
    """Activate a model in PostgreSQL and hot-swap live weights when applicable."""
    sf = request.app.state.db_session_factory
    row = await activate_db_model(sf, model_id=model_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Model not found")

    hot_swapped = False
    if row.phase == "YOLO":
        vision_worker = getattr(request.app.state, "vision_worker", None)
        resolved = resolve_weights_path(row.weights_path)
        if vision_worker is not None and resolved.exists():
            vision_worker.reload_weights(resolved)
            hot_swapped = True
    elif row.phase == "CNN_BC":
        cnn_policy = getattr(request.app.state, "cnn_policy", None)
        resolved = resolve_weights_path(row.weights_path)
        if cnn_policy is not None and resolved.exists():
            hot_swapped = cnn_policy.reload_weights(resolved)
    elif row.phase in ("RL_PPO", "RL_DQN"):
        rl_policy = getattr(request.app.state, "rl_policy", None)
        resolved = resolve_weights_path(row.weights_path)
        if rl_policy is not None and resolved.exists():
            hot_swapped = rl_policy.reload_weights(resolved, algorithm=row.phase)

    payload = _serialize_model(row)
    payload["hot_swapped"] = hot_swapped
    return payload
