"""Thread-safe and async-safe central RoverState container."""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import AppSettings, get_settings
from app.db.models import SystemSetting

logger = logging.getLogger(__name__)

ConnectionStatus = Literal["CONNECTED", "RECONNECTING", "DISCONNECTED"]
NavigationMode = Literal["STOP", "MANUAL", "AUTO_RULE", "AUTO_CNN", "AUTO_RL"]

VALID_MODES: tuple[str, ...] = ("STOP", "MANUAL", "AUTO_RULE", "AUTO_CNN", "AUTO_RL")


@dataclass(slots=True)
class RoverTelemetry:
    """Latest telemetry snapshot received from the rover."""

    ts_ms: int = 0
    distance_cm: float = 0.0
    left_ticks: int = 0
    right_ticks: int = 0
    left_tps: float = 0.0
    right_tps: float = 0.0
    emergency_stop: bool = False
    wifi_rssi: int = 0
    received_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "ts_ms": self.ts_ms,
            "distance_cm": self.distance_cm,
            "left_ticks": self.left_ticks,
            "right_ticks": self.right_ticks,
            "left_tps": self.left_tps,
            "right_tps": self.right_tps,
            "emergency_stop": self.emergency_stop,
            "wifi_rssi": self.wifi_rssi,
        }


@dataclass(slots=True)
class ActiveSessionInfo:
    """Metadata for the currently active driving/recording session."""

    session_id: uuid.UUID | None = None
    name: str | None = None
    recorder_enabled: bool = False
    recorder_tag: str | None = None
    recorded_frames: int = 0


class RoverState:
    """Thread-safe shared state accessed by async tasks, HTTP/WS handlers, and VisionWorker."""

    def __init__(self, settings: AppSettings | None = None) -> None:
        self._lock = threading.RLock()
        cfg = settings or get_settings()

        # Video frames (single-slot overwrite buffers)
        self._raw_frame: np.ndarray | None = None
        self._raw_jpeg: bytes | None = None
        self._raw_frame_ts: float = 0.0
        self._stream_fps: float = 0.0

        self._annotated_frame: np.ndarray | None = None
        self._annotated_jpeg: bytes | None = None
        self._annotated_ts: float = 0.0

        # Vision detections
        self._detections: list[dict[str, Any]] = []
        self._inference_fps: float = 0.0

        # Telemetry & connection
        self._telemetry = RoverTelemetry()
        self._connection_status: ConnectionStatus = "DISCONNECTED"
        self._ws_rtt_ms: float | None = None

        # Navigation & last command
        self._mode: NavigationMode = "STOP"
        self._cmd_direction: str = "stop"
        self._cmd_speed: int = 0
        self._cmd_left_speed: int | None = None
        self._cmd_right_speed: int | None = None

        # Session & recorder
        self._session = ActiveSessionInfo()

        # Optional Stage 6 planner/map snapshot provider
        self._map_snapshot_provider: Callable[[], dict[str, Any]] | None = None

        # Hot-reloadable runtime parameters (defaults overridden from PostgreSQL system_settings)
        self._runtime_params: dict[str, Any] = {
            "safe_stop_cm": cfg.navigation.safe_stop_cm,
            "caution_cm": cfg.navigation.caution_cm,
            "default_cruise_speed": cfg.navigation.default_cruise_speed,
            "yolo_conf": cfg.vision.confidence_threshold,
            "pid_kp": 1.2,
            "pid_ki": 0.4,
        }

    # --- Video & Vision ---

    def update_raw_frame(
        self,
        frame_bgr: np.ndarray,
        jpeg_bytes: bytes,
        fps: float,
        timestamp: float | None = None,
    ) -> None:
        """Overwrite the single-slot raw frame buffer."""
        ts = timestamp if timestamp is not None else time.monotonic()
        with self._lock:
            self._raw_frame = frame_bgr
            self._raw_jpeg = jpeg_bytes
            self._raw_frame_ts = ts
            self._stream_fps = fps

    def get_raw_frame(self) -> tuple[np.ndarray | None, float]:
        """Return a copy-free reference to the latest BGR frame and its timestamp."""
        with self._lock:
            return self._raw_frame, self._raw_frame_ts

    def update_vision_result(
        self,
        detections: list[dict[str, Any]],
        annotated_frame: np.ndarray | None = None,
        annotated_jpeg: bytes | None = None,
        inference_fps: float = 0.0,
    ) -> None:
        """Store latest YOLOv8 detections and optional annotated frame."""
        with self._lock:
            self._detections = list(detections)
            self._annotated_frame = annotated_frame
            self._annotated_jpeg = annotated_jpeg
            self._annotated_ts = time.monotonic()
            self._inference_fps = inference_fps

    def get_stream_jpeg(self, overlay: bool = True) -> bytes | None:
        """Return annotated JPEG when overlay=True and available, otherwise raw JPEG."""
        with self._lock:
            if overlay and self._annotated_jpeg is not None:
                return self._annotated_jpeg
            return self._raw_jpeg

    def get_detections(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._detections)

    @property
    def stream_fps(self) -> float:
        with self._lock:
            return self._stream_fps

    @property
    def inference_fps(self) -> float:
        with self._lock:
            return self._inference_fps

    # --- Telemetry & Connection ---

    def update_telemetry(self, payload: dict[str, Any]) -> None:
        """Update rover telemetry from an incoming WebSocket telemetry JSON packet."""
        with self._lock:
            self._telemetry = RoverTelemetry(
                ts_ms=int(payload.get("ts_ms", 0)),
                distance_cm=float(payload.get("distance_cm", 0.0)),
                left_ticks=int(payload.get("left_ticks", 0)),
                right_ticks=int(payload.get("right_ticks", 0)),
                left_tps=float(payload.get("left_tps", 0.0)),
                right_tps=float(payload.get("right_tps", 0.0)),
                emergency_stop=bool(payload.get("emergency_stop", False)),
                wifi_rssi=int(payload.get("wifi_rssi", 0)),
                received_at=time.monotonic(),
            )

    def get_telemetry(self) -> RoverTelemetry:
        with self._lock:
            return RoverTelemetry(
                ts_ms=self._telemetry.ts_ms,
                distance_cm=self._telemetry.distance_cm,
                left_ticks=self._telemetry.left_ticks,
                right_ticks=self._telemetry.right_ticks,
                left_tps=self._telemetry.left_tps,
                right_tps=self._telemetry.right_tps,
                emergency_stop=self._telemetry.emergency_stop,
                wifi_rssi=self._telemetry.wifi_rssi,
                received_at=self._telemetry.received_at,
            )

    def set_connection_status(
        self, status: ConnectionStatus, rtt_ms: float | None = None
    ) -> None:
        with self._lock:
            self._connection_status = status
            if rtt_ms is not None:
                self._ws_rtt_ms = round(rtt_ms, 2)
            elif status == "DISCONNECTED":
                self._ws_rtt_ms = None

    def set_ws_rtt(self, rtt_ms: float) -> None:
        with self._lock:
            self._ws_rtt_ms = round(rtt_ms, 2)

    @property
    def connection_status(self) -> ConnectionStatus:
        with self._lock:
            return self._connection_status

    @property
    def ws_rtt_ms(self) -> float | None:
        with self._lock:
            return self._ws_rtt_ms

    # --- Navigation Mode & Command ---

    def set_mode(self, mode: NavigationMode) -> None:
        if mode not in VALID_MODES:
            raise ValueError(f"Invalid navigation mode: {mode}")
        with self._lock:
            self._mode = mode

    @property
    def mode(self) -> NavigationMode:
        with self._lock:
            return self._mode

    def set_last_command(
        self,
        direction: str,
        speed: int,
        left_speed: int | None = None,
        right_speed: int | None = None,
    ) -> None:
        with self._lock:
            self._cmd_direction = direction
            self._cmd_speed = speed
            self._cmd_left_speed = left_speed
            self._cmd_right_speed = right_speed

    def get_last_command(self) -> dict[str, Any]:
        with self._lock:
            return {
                "direction": self._cmd_direction,
                "speed": self._cmd_speed,
                "left_speed": self._cmd_left_speed,
                "right_speed": self._cmd_right_speed,
            }

    # --- Session & Recorder ---

    def set_session(
        self,
        session_id: uuid.UUID | None = None,
        name: str | None = None,
        recorder_enabled: bool | None = None,
        recorder_tag: str | None = None,
    ) -> None:
        with self._lock:
            if session_id is not None:
                self._session.session_id = session_id
            if name is not None:
                self._session.name = name
            if recorder_enabled is not None:
                self._session.recorder_enabled = recorder_enabled
            if recorder_tag is not None:
                self._session.recorder_tag = recorder_tag

    def increment_recorded_frames(self, count: int = 1) -> int:
        with self._lock:
            self._session.recorded_frames += count
            return self._session.recorded_frames

    def reset_session(self) -> None:
        with self._lock:
            self._session = ActiveSessionInfo()

    def get_session_info(self) -> ActiveSessionInfo:
        with self._lock:
            return ActiveSessionInfo(
                session_id=self._session.session_id,
                name=self._session.name,
                recorder_enabled=self._session.recorder_enabled,
                recorder_tag=self._session.recorder_tag,
                recorded_frames=self._session.recorded_frames,
            )

    # --- Runtime Parameters ---

    def update_runtime_params(self, updates: dict[str, Any]) -> None:
        with self._lock:
            self._runtime_params.update(updates)

    def get_runtime_params(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._runtime_params)

    async def load_runtime_params_from_db(
        self, session_factory: async_sessionmaker[AsyncSession]
    ) -> None:
        """Load hot-reloadable parameters from PostgreSQL system_settings if available."""
        try:
            async with session_factory() as db_session:
                rows = (await db_session.execute(select(SystemSetting))).scalars().all()
                updates = {row.key: row.value for row in rows}
                if updates:
                    self.update_runtime_params(updates)
        except Exception as exc:
            logger.warning("Could not load system_settings from PostgreSQL: %s", exc)

    def set_map_snapshot_provider(
        self, provider: Callable[[], dict[str, Any]] | None
    ) -> None:
        with self._lock:
            self._map_snapshot_provider = provider

    # --- Dashboard Snapshot ---

    def to_dashboard_packet(self) -> dict[str, Any]:
        """Build combined JSON status packet broadcast to dashboard WebSocket clients."""
        with self._lock:
            packet: dict[str, Any] = {
                "type": "status",
                "connection_status": self._connection_status,
                "ws_rtt_ms": self._ws_rtt_ms,
                "mode": self._mode,
                "telemetry": self._telemetry.to_dict(),
                "command": {
                    "direction": self._cmd_direction,
                    "speed": self._cmd_speed,
                    "left_speed": self._cmd_left_speed,
                    "right_speed": self._cmd_right_speed,
                },
                "vision": {
                    "detections": list(self._detections),
                    "detection_count": len(self._detections),
                    "inference_fps": round(self._inference_fps, 1),
                    "stream_fps": round(self._stream_fps, 1),
                },
                "recorder": {
                    "enabled": self._session.recorder_enabled,
                    "session_tag": self._session.recorder_tag,
                    "recorded_frames": self._session.recorded_frames,
                },
                "session": {
                    "id": str(self._session.session_id) if self._session.session_id else None,
                    "name": self._session.name,
                },
            }
            if self._map_snapshot_provider is not None:
                packet["planner"] = self._map_snapshot_provider()
            return packet
