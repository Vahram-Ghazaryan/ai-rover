"""Tests for configuration loading, 5-table PostgreSQL schema, constraints, and seeding."""

import uuid
from collections.abc import AsyncGenerator

import pytest
import pytest_asyncio
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app.core.config import get_settings
from app.db.models import AIModel, SystemSetting
from app.db.seed import DEFAULT_SETTINGS, seed_defaults


@pytest_asyncio.fixture
async def db_engine() -> AsyncGenerator[AsyncEngine, None]:
    """Create a per-test async engine with NullPool to avoid cross-loop pool reuse."""
    test_engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
    try:
        yield test_engine
    finally:
        await test_engine.dispose()


@pytest_asyncio.fixture
async def db_session(db_engine: AsyncEngine) -> AsyncGenerator[AsyncSession, None]:
    """Create a per-test async session."""
    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session


def test_config_yaml_keys_present() -> None:
    """Verify config.yaml provides all required TRD §10.2 sections and defaults."""
    settings = get_settings()
    assert settings.rover.host
    assert settings.rover.ws_port == 8080
    assert settings.rover.stream_port == 8081
    assert settings.rover.heartbeat_interval_ms == 200
    assert settings.database.telemetry_sample_hz == 4
    assert settings.database.batch_flush_interval_s == 1.0
    assert settings.vision.confidence_threshold == 0.45
    assert settings.vision.imgsz == 320
    assert settings.navigation.loop_hz == 20
    assert settings.navigation.safe_stop_cm == 20.0
    assert settings.recorder.sample_hz == 10


@pytest.mark.asyncio
async def test_tables_and_indexes_exist(db_engine: AsyncEngine) -> None:
    """Verify Alembic created all 5 tables and required indexes."""
    async with db_engine.connect() as conn:
        table_names = await conn.run_sync(
            lambda sync_conn: set(inspect(sync_conn).get_table_names())
        )
        assert {
            "sessions",
            "telemetry_logs",
            "safety_events",
            "ai_models",
            "system_settings",
        }.issubset(table_names)

        telemetry_indexes = await conn.run_sync(
            lambda sync_conn: {
                idx["name"] for idx in inspect(sync_conn).get_indexes("telemetry_logs")
            }
        )
        assert "ix_telemetry_session_time" in telemetry_indexes

        ai_model_indexes = await conn.run_sync(
            lambda sync_conn: {idx["name"] for idx in inspect(sync_conn).get_indexes("ai_models")}
        )
        assert "uq_active_model_per_phase" in ai_model_indexes


@pytest.mark.asyncio
async def test_partial_unique_active_model_per_phase(db_session: AsyncSession) -> None:
    """PostgreSQL must reject two active models in the same phase."""
    await seed_defaults(db_session)

    duplicate_active_yolo = AIModel(
        id=uuid.uuid4(),
        name="YOLOv8 Small",
        phase="YOLO",
        version="8.0",
        weights_path="../ml/weights/yolov8s.pt",
        metrics={"mAP50": 0.62},
        is_active=True,
    )
    db_session.add(duplicate_active_yolo)
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()

    inactive_yolo = AIModel(
        id=uuid.uuid4(),
        name="YOLOv8 Small Inactive",
        phase="YOLO",
        version="8.0",
        weights_path="../ml/weights/yolov8s.pt",
        metrics={},
        is_active=False,
    )
    db_session.add(inactive_yolo)
    await db_session.commit()

    await db_session.delete(inactive_yolo)
    await db_session.commit()


@pytest.mark.asyncio
async def test_seed_defaults_is_idempotent_and_preserves_user_edits(
    db_session: AsyncSession,
) -> None:
    """Startup seed populates defaults without overwriting user-modified values."""
    await seed_defaults(db_session)

    rows = (await db_session.scalars(select(SystemSetting))).all()
    keys = {row.key for row in rows}
    expected_keys = {item["key"] for item in DEFAULT_SETTINGS}
    assert expected_keys.issubset(keys)

    setting = await db_session.get(SystemSetting, "safe_stop_cm")
    assert setting is not None
    original_val = setting.value

    setting.value = 27.5
    await db_session.commit()

    try:
        await seed_defaults(db_session)
        await db_session.refresh(setting)
        assert setting.value == 27.5
    finally:
        await db_session.execute(
            text("UPDATE system_settings SET value = :val WHERE key = 'safe_stop_cm'"),
            {"val": str(original_val)},
        )
        await db_session.commit()
