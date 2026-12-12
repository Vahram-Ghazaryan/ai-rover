"""Tests for ROV-006: NavigationManager, ManualPolicy, and Dashboard WS/Video endpoints."""

from __future__ import annotations

import asyncio
import contextlib
import json
import socket
import time

import httpx
import pytest
import uvicorn
import websockets
from rover_sim.server import VirtualRoverServer

from app.core.config import AppSettings, RoverConfig
from app.core.state import RoverState
from app.main import create_app
from app.navigation.base import BaseNavigationPolicy, ControlAction, Observation
from app.navigation.manager import NavigationManager
from app.navigation.manual_policy import ManualPolicy


def _get_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


async def _wait_until(predicate, timeout: float = 3.0, interval: float = 0.05) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        await asyncio.sleep(interval)
    raise AssertionError(f"Condition not met within {timeout}s")


def test_manual_policy_throttle_scaling_and_staleness() -> None:
    policy = ManualPolicy(max_throttle=50, stale_timeout_s=0.1)
    obs = Observation(frame_bgr=None)

    policy.set_input("forward", 80)
    action = policy.compute_action(obs)
    assert action.direction == "forward"
    assert action.speed == 40

    # Max throttle clamped to [30, 100]
    policy.set_max_throttle(10)
    action_min = policy.compute_action(obs)
    assert action_min.speed == 24  # 80 * 30% = 24

    # Staleness timeout forces stop
    time.sleep(0.15)
    stale_action = policy.compute_action(obs)
    assert stale_action.direction == "stop"
    assert stale_action.speed == 0


class _SpyRoverWS:
    def __init__(self) -> None:
        self.calls: list[tuple[str, int]] = []

    async def send_stop(self) -> bool:
        self.calls.append(("stop", 0))
        return True

    async def send_cmd(self, direction: str, speed: int) -> bool:
        self.calls.append((direction, speed))
        return True

    async def send_diff_cmd(self, left_speed: int, right_speed: int) -> bool:
        self.calls.append(("diff", left_speed + right_speed))
        return True


class _ForwardDummyPolicy(BaseNavigationPolicy):
    def compute_action(self, obs: Observation) -> ControlAction:
        return ControlAction(direction="forward", speed=55)


@pytest.mark.asyncio
async def test_mode_switch_sends_immediate_stop_before_new_policy() -> None:
    state = RoverState()
    spy_ws = _SpyRoverWS()
    manager = NavigationManager(state=state, rover_ws=spy_ws)  # type: ignore[arg-type]
    manager.register_policy("AUTO_RULE", _ForwardDummyPolicy())

    await manager.set_mode("MANUAL")
    assert spy_ws.calls == [("stop", 0)]
    assert state.mode == "MANUAL"

    await manager.set_mode("AUTO_RULE")
    assert spy_ws.calls == [("stop", 0), ("stop", 0)]
    assert state.mode == "AUTO_RULE"

    await manager.step_once()
    assert spy_ws.calls[-1] == ("forward", 55)

    await manager.emergency_stop()
    assert state.mode == "STOP"
    assert spy_ws.calls[-1] == ("stop", 0)


@pytest.mark.asyncio
async def test_dashboard_ws_drives_virtual_rover_and_streams_video() -> None:
    sim_ws_port = _get_free_port()
    sim_stream_port = _get_free_port()
    api_port = _get_free_port()

    sim = VirtualRoverServer(
        host="127.0.0.1",
        ws_port=sim_ws_port,
        stream_port=sim_stream_port,
        fps=24,
    )
    await sim.start()

    settings = AppSettings(
        rover=RoverConfig(
            host="127.0.0.1",
            ws_port=sim_ws_port,
            stream_port=sim_stream_port,
            heartbeat_interval_ms=200,
        )
    )
    app = create_app(settings=settings)
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=api_port, log_level="warning")
    )
    server_task = asyncio.create_task(server.serve())

    try:
        await _wait_until(lambda: server.started, timeout=3.0)
        rover_state: RoverState = app.state.rover_state
        await _wait_until(
            lambda: rover_state.connection_status == "CONNECTED"
            and rover_state.get_raw_frame()[0] is not None,
            timeout=3.0,
        )

        # 1. Drive Virtual Rover via /ws/dashboard
        ws_url = f"ws://127.0.0.1:{api_port}/ws/dashboard"
        async with websockets.connect(ws_url) as ws:
            initial = json.loads(await asyncio.wait_for(ws.recv(), timeout=2.0))
            assert initial["type"] == "status"
            assert initial["mode"] == "STOP"

            await ws.send(json.dumps({"type": "set_mode", "mode": "MANUAL"}))
            await ws.send(
                json.dumps({"type": "manual_input", "direction": "forward", "speed": 70})
            )

            # Confirm Virtual Rover wheels move and dashboard reflects telemetry
            moved = False
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                pkt = json.loads(await asyncio.wait_for(ws.recv(), timeout=1.0))
                if (
                    pkt["mode"] == "MANUAL"
                    and pkt["telemetry"]["left_ticks"] > 0
                    and pkt["telemetry"]["right_ticks"] > 0
                ):
                    moved = True
                    break
            assert moved, "Virtual Rover did not move forward via /ws/dashboard"

            # Emergency stop resets mode to STOP
            await ws.send(json.dumps({"type": "emergency_stop"}))
            await _wait_until(lambda: rover_state.mode == "STOP", timeout=1.0)

        # 2. Stream MJPEG concurrently to two browser clients via /api/video/stream
        stream_url = f"http://127.0.0.1:{api_port}/api/video/stream?overlay=true"

        async def _read_one_jpeg(client: httpx.AsyncClient) -> bytes:
            buf = bytearray()
            async with client.stream("GET", stream_url) as resp:
                assert resp.status_code == 200
                async for chunk in resp.aiter_bytes():
                    buf.extend(chunk)
                    soi = buf.find(b"\xff\xd8")
                    eoi = buf.find(b"\xff\xd9", soi + 2) if soi != -1 else -1
                    if soi != -1 and eoi != -1:
                        return bytes(buf[soi : eoi + 2])
            raise AssertionError("Stream ended before JPEG frame was received")

        async with httpx.AsyncClient(timeout=5.0) as client:
            jpg1, jpg2 = await asyncio.gather(
                _read_one_jpeg(client),
                _read_one_jpeg(client),
            )
            assert jpg1.startswith(b"\xff\xd8") and jpg1.endswith(b"\xff\xd9")
            assert jpg2.startswith(b"\xff\xd8") and jpg2.endswith(b"\xff\xd9")
    finally:
        server.should_exit = True
        with contextlib.suppress(asyncio.CancelledError):
            await server_task
        await sim.stop()
