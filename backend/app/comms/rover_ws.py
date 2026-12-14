"""Persistent async WebSocket client for Rover control commands and 20 Hz telemetry."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from typing import Any

import websockets
from websockets.asyncio.client import ClientConnection

from app.core.state import RoverState

logger = logging.getLogger(__name__)


class RoverWebSocketClient:
    """Manages persistent WS connection, monotonic seq commands, ping/RTT, and telemetry."""

    def __init__(
        self,
        state: RoverState,
        host: str,
        port: int,
        path: str = "/ws",
        heartbeat_interval_ms: int = 200,
        min_backoff_s: float = 0.5,
        max_backoff_s: float = 2.0,
        safety_logger: Any | None = None,
    ) -> None:
        self.state = state
        self.url = f"ws://{host}:{port}{path}"
        self.heartbeat_interval_s = max(0.05, heartbeat_interval_ms / 1000.0)
        self.min_backoff_s = min_backoff_s
        self.max_backoff_s = max_backoff_s
        self.safety_logger = safety_logger

        self._running = False
        self._task: asyncio.Task[None] | None = None
        self._ws: ClientConnection | None = None
        self._send_lock = asyncio.Lock()
        self._seq: int = 0
        self._last_tx_time: float = 0.0
        self._last_estop_state: bool = False
        self._had_connected_once: bool = False

    def start(self) -> None:
        """Start the persistent WebSocket client background task."""
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._run_loop(), name="rover_ws_client")

    async def stop(self) -> None:
        """Stop the WebSocket client and close any active connection."""
        self._running = False
        ws = self._ws
        if ws is not None:
            with contextlib.suppress(Exception):
                await ws.close()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        self._ws = None
        self.state.set_connection_status("DISCONNECTED")

    @property
    def is_connected(self) -> bool:
        return self._ws is not None and self.state.connection_status == "CONNECTED"

    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    async def _send_json(self, payload: dict[str, Any]) -> bool:
        ws = self._ws
        if ws is None:
            return False
        raw = json.dumps(payload)
        async with self._send_lock:
            if self._ws is None:
                return False
            try:
                await self._ws.send(raw)
                self._last_tx_time = time.monotonic()
                return True
            except Exception as exc:
                logger.debug("WebSocket send failed: %s", exc)
                return False

    async def send_cmd(self, direction: str, speed: int) -> bool:
        """Send a discrete motor command (forward/backward/left/right/stop)."""
        clamped_speed = max(0, min(100, int(speed)))
        self.state.set_last_command(direction=direction, speed=clamped_speed)
        return await self._send_json(
            {
                "type": "cmd",
                "seq": self._next_seq(),
                "direction": direction,
                "speed": clamped_speed,
            }
        )

    async def send_diff_cmd(self, left_speed: int, right_speed: int) -> bool:
        """Send a differential drive command (-100..100 per side)."""
        left_clamped = max(-100, min(100, int(left_speed)))
        right_clamped = max(-100, min(100, int(right_speed)))
        avg_speed = (abs(left_clamped) + abs(right_clamped)) // 2
        direction = "stop" if left_clamped == 0 and right_clamped == 0 else "diff"
        self.state.set_last_command(
            direction=direction,
            speed=avg_speed,
            left_speed=left_clamped,
            right_speed=right_clamped,
        )
        return await self._send_json(
            {
                "type": "diff_cmd",
                "seq": self._next_seq(),
                "left_speed": left_clamped,
                "right_speed": right_clamped,
            }
        )

    async def send_stop(self) -> bool:
        """Immediately dispatch a stop command to the rover."""
        return await self.send_cmd("stop", 0)

    async def send_config(
        self,
        pid_kp: float | None = None,
        pid_ki: float | None = None,
    ) -> bool:
        """Push updated PID gains to the rover/simulator over WebSocket."""
        payload: dict[str, Any] = {"type": "config", "seq": self._next_seq()}
        if pid_kp is not None:
            payload["pid_kp"] = float(pid_kp)
        if pid_ki is not None:
            payload["pid_ki"] = float(pid_ki)
        return await self._send_json(payload)

    async def _heartbeat_loop(self, ws: ClientConnection) -> None:
        """Send 200 ms JSON ping when idle and measure WS protocol RTT."""
        while self._running and self._ws is ws:
            await asyncio.sleep(self.heartbeat_interval_s)
            if not self._running or self._ws is not ws:
                break

            now_mono = time.monotonic()
            # Keep firmware watchdog alive with JSON ping when idle
            if now_mono - self._last_tx_time >= self.heartbeat_interval_s * 0.9:
                sent = await self._send_json(
                    {"type": "ping", "ts": int(time.time() * 1000)}
                )
                if not sent:
                    break

            # Measure WebSocket protocol-level ping/pong RTT
            try:
                t0 = time.perf_counter()
                pong_waiter = await ws.ping()
                await asyncio.wait_for(pong_waiter, timeout=2.0)
                rtt_ms = (time.perf_counter() - t0) * 1000.0
                self.state.set_ws_rtt(rtt_ms)
            except asyncio.CancelledError:
                raise
            except Exception:
                break

    async def _receive_loop(self, ws: ClientConnection) -> None:
        async for raw_msg in ws:
            if not self._running:
                break
            if isinstance(raw_msg, bytes):
                raw_msg = raw_msg.decode("utf-8", errors="ignore")
            try:
                msg = json.loads(raw_msg)
            except json.JSONDecodeError:
                continue

            msg_type = msg.get("type")
            if msg_type == "telemetry":
                self.state.update_telemetry(msg)
                estop_now = bool(msg.get("emergency_stop", False))
                if estop_now and not self._last_estop_state and self.safety_logger is not None:
                    last_cmd = self.state.get_last_command()
                    with contextlib.suppress(Exception):
                        await self.safety_logger.log_event(
                            event_type="EMERGENCY_STOP",
                            severity="CRITICAL",
                            details={
                                "source": "rover_telemetry",
                                "distance_cm": float(msg.get("distance_cm", 0.0)),
                                "mode": self.state.mode,
                                "last_speed": int(last_cmd.get("speed", 0)),
                            },
                        )
                self._last_estop_state = estop_now
            elif msg_type == "pong" and "ts" in msg:
                rtt_ms = max(0.0, time.time() * 1000.0 - float(msg["ts"]))
                self.state.set_ws_rtt(rtt_ms)

    async def _run_loop(self) -> None:
        backoff = self.min_backoff_s
        while self._running:
            try:
                async with websockets.connect(
                    self.url,
                    open_timeout=3.0,
                    close_timeout=1.0,
                    ping_interval=None,  # Managed explicitly by _heartbeat_loop
                ) as ws:
                    self._ws = ws
                    self._last_tx_time = time.monotonic()
                    self.state.set_connection_status("CONNECTED")
                    if self._had_connected_once and self.safety_logger is not None:
                        with contextlib.suppress(Exception):
                            await self.safety_logger.log_event(
                                event_type="WIFI_RECONNECT",
                                severity="INFO",
                                details={"url": self.url},
                            )
                    self._had_connected_once = True
                    backoff = self.min_backoff_s
                    logger.info("Connected to rover WebSocket at %s", self.url)

                    hb_task = asyncio.create_task(
                        self._heartbeat_loop(ws), name="rover_ws_heartbeat"
                    )
                    try:
                        await self._receive_loop(ws)
                    finally:
                        hb_task.cancel()
                        with contextlib.suppress(asyncio.CancelledError):
                            await hb_task
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.debug("Rover WebSocket error (%s): %s", self.url, exc)
            finally:
                self._ws = None

            if not self._running:
                break

            self.state.set_connection_status("RECONNECTING")
            if self._had_connected_once and self.safety_logger is not None:
                with contextlib.suppress(Exception):
                    await self.safety_logger.log_event(
                        event_type="WIFI_LOST",
                        severity="WARN",
                        details={"url": self.url},
                    )
            await asyncio.sleep(backoff)
            backoff = min(self.max_backoff_s, backoff * 2.0)

        self.state.set_connection_status("DISCONNECTED")
