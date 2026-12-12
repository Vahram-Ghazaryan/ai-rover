"""Idempotent database startup seeding for system_settings and default AI models."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AIModel, SystemSetting

DEFAULT_SETTINGS: list[dict[str, Any]] = [
    {
        "key": "safe_stop_cm",
        "value": 20.0,
        "description": "Minimum HC-SR04 distance (cm) before autonomous brake reflex.",
    },
    {
        "key": "caution_cm",
        "value": 40.0,
        "description": "Caution zone threshold (cm) triggering obstacle avoidance.",
    },
    {
        "key": "default_cruise_speed",
        "value": 60,
        "description": "Default autonomous cruise speed percentage (0-100).",
    },
    {
        "key": "yolo_conf",
        "value": 0.45,
        "description": "Minimum YOLOv8 detection confidence threshold.",
    },
    {
        "key": "pid_kp",
        "value": 1.2,
        "description": "Proportional gain for straight-line wheel encoder sync.",
    },
    {
        "key": "pid_ki",
        "value": 0.4,
        "description": "Integral gain for straight-line wheel encoder sync.",
    },
]

DEFAULT_YOLO_MODEL: dict[str, Any] = {
    "name": "YOLOv8 Nano",
    "phase": "YOLO",
    "version": "8.0",
    "weights_path": "../ml/weights/yolov8n.pt",
    "metrics": {},
    "is_active": True,
}


async def seed_defaults(session: AsyncSession) -> None:
    """Populate default system_settings and default YOLO model without overwriting user data."""
    stmt = pg_insert(SystemSetting).values(DEFAULT_SETTINGS)
    stmt = stmt.on_conflict_do_nothing(index_elements=[SystemSetting.key])
    await session.execute(stmt)

    existing_yolo = await session.scalar(
        select(AIModel.id).where(AIModel.phase == DEFAULT_YOLO_MODEL["phase"]).limit(1)
    )
    if existing_yolo is None:
        session.add(AIModel(**DEFAULT_YOLO_MODEL))

    await session.commit()
