"""FastAPI Control Station Backend entry point and lifecycle management."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.dashboard_ws import DashboardBroadcaster
from app.api.dashboard_ws import router as dashboard_router
from app.comms.rover_ws import RoverWebSocketClient
from app.comms.video_receiver import VideoReceiver
from app.core.config import AppSettings, get_settings
from app.core.state import RoverState
from app.db.engine import async_session_factory
from app.navigation.manager import NavigationManager
from app.navigation.rule_policy import RuleBasedYoloPolicy
from app.vision.detector import VisionWorker


def create_app(settings: AppSettings | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    cfg = settings or get_settings()
    rover_state = RoverState(settings=cfg)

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
    )
    nav_manager.register_policy("AUTO_RULE", RuleBasedYoloPolicy(state=rover_state))
    broadcaster = DashboardBroadcaster(state=rover_state, broadcast_hz=20)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        await rover_state.load_runtime_params_from_db(async_session_factory)
        video_receiver.start()
        vision_worker.start()
        rover_ws.start()
        nav_manager.start()
        broadcaster.start()
        try:
            yield
        finally:
            await broadcaster.stop()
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
    application.state.rover_state = rover_state
    application.state.video_receiver = video_receiver
    application.state.vision_worker = vision_worker
    application.state.rover_ws = rover_ws
    application.state.nav_manager = nav_manager
    application.state.dashboard_broadcaster = broadcaster

    application.include_router(dashboard_router)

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
