"""Tests for ROV-005: RoverState, VideoReceiver, and RoverWebSocketClient."""

from __future__ import annotations

import asyncio
import socket
import time

import pytest
from rover_sim.server import VirtualRoverServer

from app.comms.rover_ws import RoverWebSocketClient
from app.comms.video_receiver import VideoReceiver
from app.core.state import RoverState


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


@pytest.mark.asyncio
async def test_rover_ws_connects_and_recovers_within_2s() -> None:
    ws_port = _get_free_port()
    stream_port = _get_free_port()
    sim = VirtualRoverServer(host="127.0.0.1", ws_port=ws_port, stream_port=stream_port)
    await sim.start()

    state = RoverState()
    client = RoverWebSocketClient(
        state=state,
        host="127.0.0.1",
        port=ws_port,
        heartbeat_interval_ms=200,
        min_backoff_s=0.2,
        max_backoff_s=1.0,
    )
    client.start()
    try:
        await _wait_until(lambda: state.connection_status == "CONNECTED", timeout=2.0)
        await _wait_until(lambda: state.get_telemetry().ts_ms > 0, timeout=2.0)
        assert state.get_telemetry().wifi_rssi == -54

        # Simulate Virtual Rover restart
        await sim.stop()
        await _wait_until(lambda: state.connection_status == "RECONNECTING", timeout=2.0)

        sim = VirtualRoverServer(host="127.0.0.1", ws_port=ws_port, stream_port=stream_port)
        await sim.start()

        t0 = time.monotonic()
        await _wait_until(lambda: state.connection_status == "CONNECTED", timeout=2.0)
        recovery_s = time.monotonic() - t0
        assert recovery_s <= 2.0
    finally:
        await client.stop()
        await sim.stop()


@pytest.mark.asyncio
async def test_idle_ping_keeps_watchdog_alive_and_measures_rtt() -> None:
    ws_port = _get_free_port()
    stream_port = _get_free_port()
    sim = VirtualRoverServer(host="127.0.0.1", ws_port=ws_port, stream_port=stream_port)
    await sim.start()

    state = RoverState()
    client = RoverWebSocketClient(
        state=state,
        host="127.0.0.1",
        port=ws_port,
        heartbeat_interval_ms=150,
    )
    client.start()
    try:
        await _wait_until(lambda: state.connection_status == "CONNECTED", timeout=2.0)
        # Wait longer than the 500 ms firmware watchdog while idle
        await asyncio.sleep(0.65)
        assert state.ws_rtt_ms is not None
        assert state.ws_rtt_ms < 50.0
        # Watchdog should have been kept alive by 150ms ping
        assert not sim.firmware.watchdog_triggered
        assert sim.firmware.sim_time_ms - sim.firmware.last_cmd_ms < 500
    finally:
        await client.stop()
        await sim.stop()


@pytest.mark.asyncio
async def test_video_receiver_ingests_frames_at_target_fps() -> None:
    ws_port = _get_free_port()
    stream_port = _get_free_port()
    sim = VirtualRoverServer(
        host="127.0.0.1",
        ws_port=ws_port,
        stream_port=stream_port,
        fps=24,
    )
    await sim.start()

    state = RoverState()
    receiver = VideoReceiver(state=state, host="127.0.0.1", port=stream_port)
    receiver.start()
    try:
        await _wait_until(
            lambda: state.get_raw_frame()[0] is not None and state.stream_fps > 5.0,
            timeout=3.0,
        )
        frame_bgr, ts = state.get_raw_frame()
        assert frame_bgr is not None
        assert frame_bgr.shape == (240, 320, 3)
        assert ts > 0.0

        jpeg = state.get_stream_jpeg(overlay=False)
        assert jpeg is not None
        assert jpeg.startswith(b"\xff\xd8")
        assert jpeg.endswith(b"\xff\xd9")

        # Let it stream briefly and verify single-slot overwrite stays healthy
        await asyncio.sleep(0.5)
        assert state.stream_fps >= 15.0
    finally:
        await receiver.stop()
        await sim.stop()
