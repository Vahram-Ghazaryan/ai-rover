"""Dashboard WebSocket (/ws/dashboard) and MJPEG stream (/api/video/stream) endpoints."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import AsyncGenerator
from typing import Any

from fastapi import APIRouter, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse

from app.core.state import VALID_MODES, RoverState
from app.navigation.manager import NavigationManager

logger = logging.getLogger(__name__)

MJPEG_BOUNDARY = "frame"

router = APIRouter()


class DashboardBroadcaster:
    """Broadcasts combined 20 Hz status JSON packets to all connected dashboard clients."""

    def __init__(self, state: RoverState, broadcast_hz: int = 20) -> None:
        self.state = state
        self.broadcast_hz = max(1, broadcast_hz)
        self._clients: set[WebSocket] = set()
        self._running = False
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._broadcast_loop(), name="dashboard_broadcaster")

    async def stop(self) -> None:
        self._running = False
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        for ws in list(self._clients):
            with contextlib.suppress(Exception):
                await ws.close()
        self._clients.clear()

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self._clients.add(websocket)
        # Send immediate snapshot so the UI hydrates without waiting 50 ms
        with contextlib.suppress(Exception):
            await websocket.send_text(json.dumps(self.state.to_dashboard_packet()))

    def disconnect(self, websocket: WebSocket) -> None:
        self._clients.discard(websocket)

    async def broadcast_event(self, payload: dict[str, Any]) -> None:
        """Broadcast an immediate JSON event to all connected dashboard clients."""
        if not self._clients:
            return
        raw = json.dumps(payload)
        stale: list[WebSocket] = []
        for ws in list(self._clients):
            try:
                await ws.send_text(raw)
            except Exception:
                stale.append(ws)
        for ws in stale:
            self._clients.discard(ws)

    async def _broadcast_loop(self) -> None:
        interval = 1.0 / self.broadcast_hz
        while self._running:
            if self._clients:
                payload = json.dumps(self.state.to_dashboard_packet())
                stale: list[WebSocket] = []
                for ws in list(self._clients):
                    try:
                        await ws.send_text(payload)
                    except Exception:
                        stale.append(ws)
                for ws in stale:
                    self._clients.discard(ws)
            await asyncio.sleep(interval)


@router.get("/api/video/stream")
async def video_stream(
    request: Request,
    overlay: bool = Query(default=True),
) -> StreamingResponse:
    """Stream multipart/x-mixed-replace MJPEG frames to browser clients."""
    state: RoverState = request.app.state.rover_state

    async def frame_generator() -> AsyncGenerator[bytes, None]:
        interval = 0.04  # ~25 FPS cap
        try:
            while not await request.is_disconnected():
                jpg = state.get_stream_jpeg(overlay=overlay)
                if jpg:
                    header = (
                        f"--{MJPEG_BOUNDARY}\r\n"
                        "Content-Type: image/jpeg\r\n"
                        f"Content-Length: {len(jpg)}\r\n\r\n"
                    ).encode("ascii")
                    yield header + jpg + b"\r\n"
                await asyncio.sleep(interval)
        except asyncio.CancelledError:
            return

    return StreamingResponse(
        frame_generator(),
        media_type=f"multipart/x-mixed-replace; boundary={MJPEG_BOUNDARY}",
        headers={
            "Cache-Control": "no-cache, private",
            "Pragma": "no-cache",
        },
    )


async def _handle_dashboard_message(
    msg: dict[str, Any],
    websocket: WebSocket,
    state: RoverState,
    nav_manager: NavigationManager,
) -> None:
    msg_type = msg.get("type")

    if msg_type == "manual_input":
        direction = str(msg.get("direction", "stop"))
        speed = int(msg.get("speed", 0))
        max_throttle = msg.get("max_throttle")
        nav_manager.handle_manual_input(
            direction=direction,
            speed=speed,
            max_throttle=int(max_throttle) if max_throttle is not None else None,
        )
    elif msg_type == "set_mode":
        mode = str(msg.get("mode", "")).upper()
        if mode not in VALID_MODES:
            await websocket.send_text(
                json.dumps({"type": "error", "message": f"Invalid mode: {mode}"})
            )
            return
        await nav_manager.set_mode(mode)  # type: ignore[arg-type]
    elif msg_type == "emergency_stop":
        await nav_manager.emergency_stop()
    elif msg_type == "recorder":
        enabled = bool(msg.get("enabled", False))
        session_tag = msg.get("session_tag")
        dataset_logger = getattr(websocket.app.state, "dataset_logger", None)
        if dataset_logger is not None:
            if enabled:
                session_info = state.get_session_info()
                session_id = session_info.session_id
                if session_id is None:
                    sf = getattr(websocket.app.state, "db_session_factory", None)
                    if sf is not None:
                        from app.db.repositories import start_db_session

                        with contextlib.suppress(Exception):
                            row = await start_db_session(
                                sf,
                                name=str(session_tag) if session_tag else "Recorded Run",
                                mode=state.mode,
                            )
                            session_id = row.id
                            state.set_session(session_id=row.id, name=row.name)
                await dataset_logger.start_recording(
                    session_id=session_id,
                    session_tag=str(session_tag) if session_tag is not None else None,
                )
            else:
                await dataset_logger.stop_recording()
        else:
            state.set_session(
                recorder_enabled=enabled,
                recorder_tag=str(session_tag) if session_tag is not None else None,
            )
    elif msg_type == "set_throttle":
        max_throttle = msg.get("max_throttle")
        if max_throttle is not None:
            nav_manager.manual_policy.set_max_throttle(int(max_throttle))
    elif msg_type == "set_goal":
        x = msg.get("x")
        y = msg.get("y")
        algorithm = msg.get("algorithm")
        if x is not None and y is not None:
            await nav_manager.set_goal(
                float(x),
                float(y),
                algorithm=str(algorithm) if algorithm is not None else None,
            )
    elif msg_type == "clear_goal":
        nav_manager.clear_goal()
    elif msg_type == "set_planner_algorithm":
        algorithm = msg.get("algorithm")
        if algorithm in ("astar", "dijkstra"):
            nav_manager.planner.set_algorithm(str(algorithm))
    elif msg_type == "reset_map":
        nav_manager.reset_map()


@router.websocket("/ws/dashboard")
async def dashboard_websocket(websocket: WebSocket) -> None:
    """Bidirectional WebSocket for operator commands and 20 Hz rover status updates."""
    app = websocket.app
    state: RoverState = app.state.rover_state
    nav_manager: NavigationManager = app.state.nav_manager
    broadcaster: DashboardBroadcaster = app.state.dashboard_broadcaster

    await broadcaster.connect(websocket)
    try:
        while True:
            raw_text = await websocket.receive_text()
            try:
                msg = json.loads(raw_text)
            except json.JSONDecodeError:
                continue
            if not isinstance(msg, dict):
                continue
            await _handle_dashboard_message(msg, websocket, state, nav_manager)
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        logger.debug("Dashboard WebSocket closed with error: %s", exc)
    finally:
        broadcaster.disconnect(websocket)
