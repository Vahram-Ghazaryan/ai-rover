"""Tests for ROV-009: VisionWorker (YOLOv8), obstacle mapping, HUD overlay, and loop jitter."""

from __future__ import annotations

import asyncio
import contextlib
import socket
import time

import cv2
import httpx
import numpy as np
import pytest
import uvicorn
from rover_sim.arenas import build_indoor_lab_arena
from rover_sim.physics import RoverPhysics
from rover_sim.renderer import CameraRenderer

from app.core.config import AppSettings, RoverConfig
from app.core.state import RoverState
from app.main import create_app
from app.vision.detector import (
    VisionWorker,
    annotate_frame,
    map_obstacle_category,
    resolve_weights_path,
    select_device,
)


def test_obstacle_category_mapping_and_device_selection() -> None:
    assert map_obstacle_category("person") == "Person"
    assert map_obstacle_category("potted plant") == "Tree/Plant"
    assert map_obstacle_category("tree") == "Tree/Plant"
    assert map_obstacle_category("wall") == "Wall/Door"
    assert map_obstacle_category("door") == "Wall/Door"
    assert map_obstacle_category("chair") == "Rock/Obstacle"
    assert map_obstacle_category("rock") == "Rock/Obstacle"
    assert map_obstacle_category("skateboard") == "Other"

    assert select_device("cpu") == "cpu"
    assert select_device("auto") in {"cuda", "mps", "cpu"}


@pytest.mark.asyncio
async def test_vision_worker_nonblocking_and_overlay_toggle() -> None:
    weights = resolve_weights_path("../ml/weights/yolov8n.pt")
    assert weights.exists(), f"Expected weights at {weights}"

    state = RoverState()
    world = build_indoor_lab_arena()
    physics = RoverPhysics(world=world)
    renderer = CameraRenderer(width=320, height=240)
    frame_bgr = renderer.render_bgr(physics, world)
    ok, raw_buf = cv2.imencode(".jpg", frame_bgr)
    assert ok
    raw_jpeg = raw_buf.tobytes()

    state.update_telemetry(
        {
            "ts_ms": 1000,
            "distance_cm": 55.0,
            "left_ticks": 10,
            "right_ticks": 10,
            "left_tps": 25.0,
            "right_tps": 25.0,
            "emergency_stop": False,
            "wifi_rssi": -50,
        }
    )
    state.set_last_command("forward", 60)

    worker = VisionWorker(
        state=state,
        weights_path=weights,
        confidence_threshold=0.25,
        imgsz=320,
        device="auto",
    )

    # Warm up model once so first-load doesn't skew jitter measurement
    state.update_raw_frame(frame_bgr, raw_jpeg, fps=25.0, timestamp=1.0)
    assert await worker.step_once() is True

    # Measure asyncio event-loop jitter for a 20 Hz task while VisionWorker runs
    worker.start()
    max_jitter_ms = 0.0
    try:
        for idx in range(10):
            state.update_raw_frame(frame_bgr, raw_jpeg, fps=25.0, timestamp=2.0 + idx)
            t0 = time.perf_counter()
            await asyncio.sleep(0.05)  # 20 Hz tick
            jitter_ms = abs((time.perf_counter() - t0) - 0.05) * 1000.0
            if jitter_ms > max_jitter_ms:
                max_jitter_ms = jitter_ms
    finally:
        await worker.stop()

    assert max_jitter_ms < 5.0, f"Event loop jitter too high: {max_jitter_ms:.2f} ms"

    # Verify overlay=true vs overlay=false JPEGs differ and are valid
    raw_out = state.get_stream_jpeg(overlay=False)
    ann_out = state.get_stream_jpeg(overlay=True)
    assert raw_out == raw_jpeg
    assert ann_out is not None
    assert ann_out != raw_out
    decoded = cv2.imdecode(np.frombuffer(ann_out, dtype=np.uint8), cv2.IMREAD_COLOR)
    assert decoded is not None and decoded.shape == (240, 320, 3)

    # Verify thread-safe weight hot-swap
    worker.reload_weights(weights)


def test_annotate_frame_renders_boxes_and_hud() -> None:
    frame = np.zeros((240, 320, 3), dtype=np.uint8)
    state = RoverState()
    detections = [
        {"class": "Person", "raw_class": "person", "conf": 0.88, "bbox_xyxy": [110, 40, 190, 210]}
    ]
    annotated = annotate_frame(
        frame_bgr=frame,
        detections=detections,
        telemetry=state.get_telemetry(),
        last_cmd={"direction": "left", "speed": 50},
        inference_fps=24.5,
    )
    assert annotated.shape == (240, 320, 3)
    assert int(annotated.sum()) > 0


def _get_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.mark.asyncio
async def test_video_stream_endpoint_overlay_query_param() -> None:
    app = create_app(
        AppSettings(
            rover=RoverConfig(
                host="127.0.0.1",
                ws_port=_get_free_port(),
                stream_port=_get_free_port(),
            )
        )
    )
    state: RoverState = app.state.rover_state

    raw_img = np.full((240, 320, 3), 40, dtype=np.uint8)
    ann_img = np.full((240, 320, 3), 200, dtype=np.uint8)
    _, raw_buf = cv2.imencode(".jpg", raw_img)
    _, ann_buf = cv2.imencode(".jpg", ann_img)
    raw_bytes = raw_buf.tobytes()
    ann_bytes = ann_buf.tobytes()

    state.update_raw_frame(raw_img, raw_bytes, fps=20.0)
    state.update_vision_result(
        detections=[], annotated_frame=ann_img, annotated_jpeg=ann_bytes, inference_fps=20.0
    )

    api_port = _get_free_port()
    server = uvicorn.Server(
        uvicorn.Config(app=app, host="127.0.0.1", port=api_port, log_level="warning")
    )
    server_task = asyncio.create_task(server.serve())
    try:
        while not server.started:
            await asyncio.sleep(0.02)

        async def _read_one_jpeg(client: httpx.AsyncClient, url: str) -> bytes:
            buf = bytearray()
            async with client.stream("GET", url) as resp:
                assert resp.status_code == 200
                async for chunk in resp.aiter_bytes():
                    buf.extend(chunk)
                    soi = buf.find(b"\xff\xd8")
                    eoi = buf.find(b"\xff\xd9", soi + 2) if soi != -1 else -1
                    if soi != -1 and eoi != -1:
                        return bytes(buf[soi : eoi + 2])
            raise AssertionError("Stream ended before JPEG frame was received")

        async with httpx.AsyncClient(timeout=5.0) as client:
            jpg_on = await _read_one_jpeg(
                client, f"http://127.0.0.1:{api_port}/api/video/stream?overlay=true"
            )
            jpg_off = await _read_one_jpeg(
                client, f"http://127.0.0.1:{api_port}/api/video/stream?overlay=false"
            )
            assert jpg_on == ann_bytes
            assert jpg_off == raw_bytes
    finally:
        server.should_exit = True
        with contextlib.suppress(asyncio.CancelledError):
            await server_task
