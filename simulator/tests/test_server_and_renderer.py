"""Integration tests for Dual-Channel Virtual Rover server (:8080 WS + :8081 MJPEG)."""

import asyncio
import json

import aiohttp
import cv2
import numpy as np
import pytest
import websockets

from rover_sim.physics import RoverPhysics
from rover_sim.renderer import CameraRenderer
from rover_sim.server import MJPEG_BOUNDARY, VirtualRoverServer
from rover_sim.world import ArenaWorld, SceneObject


@pytest.mark.asyncio
async def test_dual_channel_ws_telemetry_and_mjpeg_stream() -> None:
    """Verify :8080 WS telemetry schema + cmd/sim_reset and :8081 MJPEG stream."""
    server = VirtualRoverServer(
        arena_name="indoor_lab",
        host="127.0.0.1",
        ws_port=18080,
        stream_port=18081,
        fps=24,
        width=320,
        height=240,
    )
    await server.start()
    try:
        # 1. Verify WebSocket telemetry schema (TRD §6.2) & commands
        async with websockets.connect("ws://127.0.0.1:18080/ws") as ws:
            raw = await asyncio.wait_for(ws.recv(), timeout=1.0)
            pkt = json.loads(raw)
            expected_keys = {
                "type",
                "ts_ms",
                "distance_cm",
                "left_ticks",
                "right_ticks",
                "left_tps",
                "right_tps",
                "emergency_stop",
                "wifi_rssi",
            }
            assert set(pkt.keys()) == expected_keys
            assert pkt["type"] == "telemetry"
            assert isinstance(pkt["ts_ms"], int)
            assert isinstance(pkt["distance_cm"], float)
            assert isinstance(pkt["emergency_stop"], bool)

            # Drive forward and verify ticks increment
            await ws.send(
                json.dumps({"type": "cmd", "seq": 1, "direction": "forward", "speed": 65})
            )
            latest = pkt
            for _ in range(15):
                latest = json.loads(await asyncio.wait_for(ws.recv(), timeout=1.0))
                if latest["left_ticks"] > 0 and latest["right_ticks"] > 0:
                    break
            assert latest["left_ticks"] > 0
            assert latest["right_ticks"] > 0

            # Test sim_reset helper
            await ws.send(json.dumps({"type": "sim_reset", "arena": "mars_yard"}))
            await asyncio.sleep(0.1)
            assert server.arena_name == "mars_yard"
            assert server.physics.left_ticks == 0

        # 2. Verify MJPEG stream delivers valid JPEG frames with expected boundary
        async with aiohttp.ClientSession() as http:
            async with http.get("http://127.0.0.1:18081/stream") as resp:
                assert resp.status == 200
                ctype = resp.headers.get("Content-Type", "")
                assert f"boundary={MJPEG_BOUNDARY}" in ctype

                buf = b""
                frames_decoded = 0
                async for chunk in resp.content.iter_chunked(4096):
                    buf += chunk
                    soi = buf.find(b"\xff\xd8")
                    eoi = buf.find(b"\xff\xd9", soi + 2) if soi != -1 else -1
                    if soi != -1 and eoi != -1:
                        jpg_bytes = buf[soi : eoi + 2]
                        buf = buf[eoi + 2 :]
                        img = cv2.imdecode(
                            np.frombuffer(jpg_bytes, dtype=np.uint8), cv2.IMREAD_COLOR
                        )
                        assert img is not None
                        assert img.shape == (240, 320, 3)
                        frames_decoded += 1
                        if frames_decoded >= 3:
                            break
                assert frames_decoded >= 3
    finally:
        await server.stop()


def test_renderer_left_right_orientation() -> None:
    """Object on rover's physical left (+y when theta=0) must render on left half of frame."""
    world = ArenaWorld(
        width_m=10.0,
        height_m=10.0,
        spawn_x=5.0,
        spawn_y=5.0,
        spawn_theta=0.0,
        objects=[
            SceneObject(
                kind="box",
                x=7.0,
                y=5.6,  # +y is physical LEFT when facing +x (theta=0)
                width=0.4,
                depth=0.4,
                height=0.8,
                color_bgr=(0, 0, 255),  # pure red
            )
        ],
    )
    physics = RoverPhysics(world=world)
    renderer = CameraRenderer(width=320, height=240)
    frame = renderer.render_bgr(physics, world)

    # Find red pixels (R > 180, B < 50, G < 50)
    red_mask = (frame[:, :, 2] > 180) & (frame[:, :, 0] < 50) & (frame[:, :, 1] < 50)
    ys, xs = np.where(red_mask)
    assert len(xs) > 10, "Expected red box to be visible in rendered frame"
    assert float(np.mean(xs)) < 160.0, "Physical left object must appear on left half (x < 160)"
