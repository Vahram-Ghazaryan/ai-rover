"""Tests for ROV-011: 4 Hz TelemetryBatchWriter, SafetyEventLogger, and all 10 REST endpoints."""

from __future__ import annotations

import math
import time
import uuid
from collections.abc import AsyncGenerator

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.core.config import AppSettings, get_settings
from app.core.state import RoverState
from app.db.models import AIModel
from app.db.repositories import SafetyEventLogger, TelemetryBatchWriter
from app.db.seed import seed_defaults
from app.main import create_app
from app.navigation.base import Observation
from app.navigation.rule_policy import RuleBasedYoloPolicy


@pytest_asyncio.fixture
async def db_factory() -> AsyncGenerator[async_sessionmaker[AsyncSession], None]:
    engine: AsyncEngine = create_async_engine(get_settings().database_url, poolclass=NullPool)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as db:
        await seed_defaults(db)
    try:
        yield factory
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_telemetry_batch_writer_60s_session_and_distance(
    db_factory: async_sessionmaker[AsyncSession],
) -> None:
    """240 samples (60s @ 4 Hz) batch-insert with < 1 ms loop impact and accurate distance."""
    app = create_app(AppSettings(), db_session_factory=db_factory)
    state: RoverState = app.state.rover_state
    writer: TelemetryBatchWriter = app.state.telemetry_writer

    transport = httpx.ASGITransport(app=app)
    session_id: str | None = None
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        start_resp = await client.post(
            "/api/sessions/start",
            json={"name": "ROV-011 60s Batch Test", "mode": "MANUAL"},
        )
        assert start_resp.status_code == 201
        session_id = start_resp.json()["id"]

        # Simulate 240 samples (60 seconds @ 4 Hz), advancing 1 tick per sample
        max_sample_ms = 0.0
        for i in range(240):
            state.update_telemetry(
                {
                    "ts_ms": i * 250,
                    "distance_cm": 85.0,
                    "left_ticks": i,
                    "right_ticks": i,
                    "left_tps": 4.0,
                    "right_tps": 4.0,
                    "emergency_stop": False,
                    "wifi_rssi": -52,
                }
            )
            state.set_last_command("forward", 60)
            t0 = time.perf_counter()
            assert writer.sample_once() is True
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            if elapsed_ms > max_sample_ms:
                max_sample_ms = elapsed_ms

        assert max_sample_ms < 1.0, f"sample_once took {max_sample_ms:.3f} ms"
        flushed = await writer.flush()
        assert flushed == 240

        stop_resp = await client.post(f"/api/sessions/{session_id}/stop")
        assert stop_resp.status_code == 200
        stopped = stop_resp.json()
        expected_dist = 239 * ((math.pi * 0.065) / 20.0)
        assert abs(stopped["total_distance_m"] - expected_dist) < 0.01

        tel_resp = await client.get(f"/api/sessions/{session_id}/telemetry")
        assert tel_resp.status_code == 200
        tel_data = tel_resp.json()
        # 240 loop samples + 1 final sample captured on /stop
        assert len(tel_data["telemetry"]) == 241

        list_resp = await client.get("/api/sessions")
        assert list_resp.status_code == 200
        assert any(item["id"] == session_id for item in list_resp.json()["items"])

        del_resp = await client.delete(f"/api/sessions/{session_id}")
        assert del_resp.status_code == 200


@pytest.mark.asyncio
async def test_safety_events_and_estop_counter(
    db_factory: async_sessionmaker[AsyncSession],
) -> None:
    """E-Stop creates safety_events row and increments session.collision_estop_count."""
    app = create_app(AppSettings(), db_session_factory=db_factory)
    state: RoverState = app.state.rover_state
    safety_logger: SafetyEventLogger = app.state.safety_logger

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.post(
            "/api/sessions/start",
            json={"name": "ROV-011 Safety Test", "mode": "AUTO_RULE"},
        )
        assert resp.status_code == 201
        session_id = resp.json()["id"]

        state.update_telemetry({"ts_ms": 100, "distance_cm": 11.2, "emergency_stop": True})
        await safety_logger.log_event(
            event_type="EMERGENCY_STOP",
            severity="CRITICAL",
            details={"distance_cm": 11.2, "mode": "AUTO_RULE", "last_speed": 60},
        )

        tel_resp = await client.get(f"/api/sessions/{session_id}/telemetry")
        assert tel_resp.status_code == 200
        data = tel_resp.json()
        assert data["session"]["collision_estop_count"] == 1
        assert len(data["safety_events"]) == 1
        assert data["safety_events"][0]["event_type"] == "EMERGENCY_STOP"

        await client.delete(f"/api/sessions/{session_id}")


@pytest.mark.asyncio
async def test_settings_patch_hot_reloads_rule_policy_and_models_activate(
    db_factory: async_sessionmaker[AsyncSession],
) -> None:
    """PATCH /api/settings hot-reloads policy; POST /api/models/{id}/activate swaps."""
    app = create_app(AppSettings(), db_session_factory=db_factory)
    state: RoverState = app.state.rover_state
    policy = RuleBasedYoloPolicy(state=state)

    # Read initial safe_stop_cm to restore at end
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        get_res = await client.get("/api/settings")
        assert get_res.status_code == 200
        orig_safe_stop = float(get_res.json()["values"]["safe_stop_cm"])

        try:
            patch_res = await client.patch("/api/settings", json={"safe_stop_cm": 32.0})
            assert patch_res.status_code == 200
            assert patch_res.json()["values"]["safe_stop_cm"] == 32.0

            # RuleBasedYoloPolicy immediately treats 25.0 cm as Rule 1 (< 32.0 cm) -> backward
            action = policy.compute_action(
                Observation(frame_bgr=None, distance_cm=25.0, emergency_stop=False)
            )
            assert action.direction == "backward"
            assert action.speed == 45
        finally:
            await client.patch("/api/settings", json={"safe_stop_cm": orig_safe_stop})

        # Model registry endpoints: GET, POST, POST activate
        models_res = await client.get("/api/models")
        assert models_res.status_code == 200
        initial_models = models_res.json()["items"]
        prev_active_yolo = next(
            (m["id"] for m in initial_models if m["phase"] == "YOLO" and m["is_active"]),
            None,
        )

        create_res = await client.post(
            "/api/models",
            json={
                "name": "YOLOv8n Test HotSwap",
                "phase": "YOLO",
                "version": "8.0-test",
                "weights_path": "../ml/weights/yolov8n.pt",
                "metrics": {"mAP50": 0.55},
            },
        )
        assert create_res.status_code == 201
        new_model_id = create_res.json()["id"]

        try:
            act_res = await client.post(f"/api/models/{new_model_id}/activate")
            assert act_res.status_code == 200
            act_data = act_res.json()
            assert act_data["is_active"] is True
            assert act_data["hot_swapped"] is True
        finally:
            if prev_active_yolo:
                await client.post(f"/api/models/{prev_active_yolo}/activate")
            async with db_factory() as db:
                row = (
                    await db.execute(select(AIModel).where(AIModel.id == uuid.UUID(new_model_id)))
                ).scalar_one_or_none()
                if row is not None:
                    await db.delete(row)
                    await db.commit()
