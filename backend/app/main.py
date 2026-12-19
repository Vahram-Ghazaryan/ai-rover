"""FastAPI Control Station Backend entry point and lifecycle management."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.dashboard_ws import DashboardBroadcaster
from app.api.dashboard_ws import router as dashboard_router
from app.api.routes_models import router as models_router
from app.api.routes_sessions import router as sessions_router
from app.api.routes_settings import router as settings_router
from app.comms.rover_ws import RoverWebSocketClient
from app.comms.video_receiver import VideoReceiver
from app.core.config import AppSettings, get_settings
from app.core.state import RoverState
from app.db.engine import async_session_factory
from app.db.repositories import SafetyEventLogger, TelemetryBatchWriter
from app.navigation.cnn_policy import BehavioralCloningPolicy
from app.navigation.manager import NavigationManager
from app.navigation.rl_policy import RLPolicy
from app.navigation.rule_policy import RuleBasedYoloPolicy
from app.recorder.dataset_logger import DatasetLogger
from app.vision.detector import VisionWorker


def create_app(
    settings: AppSettings | None = None,
    db_session_factory: async_sessionmaker[AsyncSession] | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    cfg = settings or get_settings()
    sf = db_session_factory or async_session_factory
    rover_state = RoverState(settings=cfg)
    safety_logger = SafetyEventLogger(state=rover_state, session_factory=sf)

    video_receiver = VideoReceiver(
        state=rover_state,
        host=cfg.rover.host,
        port=cfg.rover.stream_port,
    )
    rover_ws = RoverWebSocketClient(
        state=rover_state,
        host=cfg.rover.host,
        port=cfg.rover.ws_port,
        heartbeat_interval_ms=cfg.rover.heartbeat_interval_ms,
        safety_logger=safety_logger,
    )
    vision_worker = VisionWorker(
        state=rover_state,
        weights_path=cfg.vision.yolo_weights,
        confidence_threshold=cfg.vision.confidence_threshold,
        imgsz=cfg.vision.imgsz,
        device=cfg.vision.device,
    )
    nav_manager = NavigationManager(
        state=rover_state,
        rover_ws=rover_ws,
        loop_hz=cfg.navigation.loop_hz,
        safety_logger=safety_logger,
    )
    cnn_policy = BehavioralCloningPolicy(state=rover_state, device="cpu")
    rl_policy = RLPolicy(
        state=rover_state,
        mapper=nav_manager.mapper,
        planner=nav_manager.planner,
        device="cpu",
    )
    nav_manager.register_policy(
        "AUTO_RULE",
        RuleBasedYoloPolicy(state=rover_state, mapper=nav_manager.mapper),
    )
    nav_manager.register_policy("AUTO_CNN", cnn_policy)
    nav_manager.register_policy("AUTO_RL", rl_policy)
    broadcaster = DashboardBroadcaster(state=rover_state, broadcast_hz=20)
    telemetry_writer = TelemetryBatchWriter(
        state=rover_state,
        session_factory=sf,
        sample_hz=cfg.database.telemetry_sample_hz,
        flush_interval_s=cfg.database.batch_flush_interval_s,
    )
    dataset_logger = DatasetLogger(
        state=rover_state,
        session_factory=sf,
        output_dir=cfg.recorder.output_dir,
        sample_hz=cfg.recorder.sample_hz,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        await rover_state.load_runtime_params_from_db(sf)
        await cnn_policy.load_active_from_db(sf)
        await rl_policy.load_active_from_db(sf)
        video_receiver.start()
        vision_worker.start()
        rover_ws.start()
        nav_manager.start()
        telemetry_writer.start()
        dataset_logger.start()
        broadcaster.start()
        try:
            yield
        finally:
            await broadcaster.stop()
            await dataset_logger.stop()
            await telemetry_writer.stop()
            await nav_manager.stop()
            await rover_ws.stop()
            await vision_worker.stop()
            await video_receiver.stop()

    application = FastAPI(
        title="4WD AI Vision Rover — Control Station Backend",
        version="0.1.0",
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    application.state.settings = cfg
    application.state.db_session_factory = sf
    application.state.rover_state = rover_state
    application.state.safety_logger = safety_logger
    application.state.telemetry_writer = telemetry_writer
    application.state.dataset_logger = dataset_logger
    application.state.video_receiver = video_receiver
    application.state.vision_worker = vision_worker
    application.state.rover_ws = rover_ws
    application.state.nav_manager = nav_manager
    application.state.cnn_policy = cnn_policy
    application.state.rl_policy = rl_policy
    application.state.dashboard_broadcaster = broadcaster

    application.include_router(dashboard_router)
    application.include_router(sessions_router)
    application.include_router(models_router)
    application.include_router(settings_router)

    @application.get("/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "connection_status": rover_state.connection_status,
            "mode": rover_state.mode,
            "ws_rtt_ms": rover_state.ws_rtt_ms,
        }

    return application


app = create_app()
