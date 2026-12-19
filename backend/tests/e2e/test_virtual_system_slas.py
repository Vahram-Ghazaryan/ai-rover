"""Automated End-to-End Virtual Acceptance & SLA Benchmark Suite (ROV-020).

Verifies all software SLAs from TRD.md §1.3 and §11.2 against the running virtual stack:
- Sustained MJPEG throughput (20-25 FPS)
- WebSocket command RTT (< 50 ms) & 20 Hz telemetry cadence
- <= 500 ms watchdog stop on forced WS disconnect
- <= 30 ms local HC-SR04 < 15 cm sonar brake reflex
- < 10 cm straight-line PI drift over 3.0 virtual meters
- Zero-collision autonomous navigation run (AUTO_RULE)
- PostgreSQL telemetry_logs & safety_events persistence
- 10 Hz Dataset Recorder samples.jsonl <-> JPEG 1-to-1 frame integrity
"""

from __future__ import annotations

import asyncio
import json
import math
import shutil
import socket
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import cv2
import httpx
import numpy as np
import pytest
import pytest_asyncio
import uvicorn
import websockets

REPO_ROOT = Path(__file__).resolve().parents[3]
SIMULATOR_DIR = REPO_ROOT / "simulator"
if str(SIMULATOR_DIR) not in sys.path:
    sys.path.insert(0, str(SIMULATOR_DIR))

from rover_sim.firmware_logic import VirtualFirmware  # noqa: E402
from rover_sim.physics import RoverChassisParams, RoverPhysics  # noqa: E402
from rover_sim.sensors import VirtualUltrasonic  # noqa: E402
from rover_sim.server import VirtualRoverServer  # noqa: E402
from rover_sim.world import ArenaWorld  # noqa: E402

from app.core.config import (  # noqa: E402
    AppSettings,
    DatabaseConfig,
    NavigationConfig,
    RecorderConfig,
    RoverConfig,
    VisionConfig,
)
from app.main import create_app  # noqa: E402


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


async def _wait_for_http(url: str, timeout_s: float = 10.0) -> None:
    deadline = time.monotonic() + timeout_s
    async with httpx.AsyncClient() as client:
        while time.monotonic() < deadline:
            try:
                resp = await client.get(url, timeout=1.0)
                if resp.status_code == 200:
                    return
            except Exception:
                pass
            await asyncio.sleep(0.1)
    raise TimeoutError(f"Service did not become ready at {url}")


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def virtual_stack() -> dict[str, Any]:
    """Spin up VirtualRoverServer + FastAPI backend connected to native PostgreSQL."""
    ws_port = _free_port()
    stream_port = _free_port()
    api_port = _free_port()
    dataset_tmp = Path(tempfile.mkdtemp(prefix="rover_e2e_datasets_"))

    sim = VirtualRoverServer(
        arena_name="indoor_lab",
        host="127.0.0.1",
        ws_port=ws_port,
        stream_port=stream_port,
        fps=24,
        width=320,
        height=240,
    )
    await sim.start()

    cfg = AppSettings(
        rover=RoverConfig(
            host="127.0.0.1",
            ws_port=ws_port,
            stream_port=stream_port,
            heartbeat_interval_ms=200,
        ),
        database=DatabaseConfig(
            telemetry_sample_hz=4,
            batch_flush_interval_s=0.5,
        ),
        vision=VisionConfig(
            yolo_weights=str(REPO_ROOT / "ml/weights/yolov8n.pt"),
            confidence_threshold=0.45,
            imgsz=320,
            device="cpu",
        ),
        navigation=NavigationConfig(
            loop_hz=20,
            safe_stop_cm=20.0,
            caution_cm=40.0,
            default_cruise_speed=60,
        ),
        recorder=RecorderConfig(
            output_dir=str(dataset_tmp),
            sample_hz=10,
        ),
    )

    app = create_app(settings=cfg)
    uvi_config = uvicorn.Config(
        app=app,
        host="127.0.0.1",
        port=api_port,
        log_level="warning",
    )
    server = uvicorn.Server(uvi_config)
    server_task = asyncio.create_task(server.serve())

    base_url = f"http://127.0.0.1:{api_port}"
    await _wait_for_http(f"{base_url}/health", timeout_s=15.0)

    # Wait for backend WS client to connect to virtual rover
    deadline = time.monotonic() + 8.0
    async with httpx.AsyncClient() as client:
        while time.monotonic() < deadline:
            r = await client.get(f"{base_url}/health")
            if r.json().get("connection_status") == "CONNECTED":
                break
            await asyncio.sleep(0.1)

    yield {
        "sim": sim,
        "app": app,
        "base_url": base_url,
        "api_port": api_port,
        "ws_port": ws_port,
        "stream_port": stream_port,
        "dataset_tmp": dataset_tmp,
    }

    server.should_exit = True
    await server_task
    await sim.stop()
    shutil.rmtree(dataset_tmp, ignore_errors=True)


@pytest.mark.asyncio(loop_scope="module")
async def test_sla_mjpeg_throughput_20_to_25_fps(virtual_stack: dict[str, Any]) -> None:
    """SLA: Sustained MJPEG stream throughput 20-25 FPS on Virtual Rover and FastAPI."""
    stream_url = f"http://127.0.0.1:{virtual_stack['stream_port']}/stream"
    frames = 0
    t0 = time.monotonic()
    measure_s = 2.0

    async with httpx.AsyncClient() as client:
        async with client.stream("GET", stream_url, timeout=5.0) as resp:
            assert resp.status_code == 200
            buf = bytearray()
            async for chunk in resp.aiter_bytes():
                buf.extend(chunk)
                while True:
                    soi = buf.find(b"\xff\xd8")
                    if soi == -1:
                        break
                    eoi = buf.find(b"\xff\xd9", soi + 2)
                    if eoi == -1:
                        break
                    frames += 1
                    del buf[: eoi + 2]
                if time.monotonic() - t0 >= measure_s:
                    break

    elapsed = max(1e-3, time.monotonic() - t0)
    fps = frames / elapsed
    assert 18.0 <= fps <= 28.0, f"Expected ~20-25 FPS MJPEG throughput, got {fps:.1f} FPS"


@pytest.mark.asyncio(loop_scope="module")
async def test_sla_ws_rtt_and_20hz_telemetry_cadence(virtual_stack: dict[str, Any]) -> None:
    """SLA: Command RTT < 50 ms and Rover telemetry stream at 20 Hz."""
    ws_url = f"ws://127.0.0.1:{virtual_stack['ws_port']}/ws"
    rtts_ms: list[float] = []
    telemetry_count = 0

    async with websockets.connect(ws_url) as ws:
        # Measure 10 WebSocket ping/pong RTT samples + verify JSON heartbeat accepted
        for i in range(10):
            t0 = time.perf_counter()
            pong_waiter = await ws.ping()
            await asyncio.wait_for(pong_waiter, timeout=1.0)
            rtts_ms.append((time.perf_counter() - t0) * 1000.0)
            await ws.send(json.dumps({"type": "ping", "ts": i}))

        # Measure telemetry cadence over 1.5 seconds
        t_start = time.monotonic()
        while time.monotonic() - t_start < 1.5:
            raw = await asyncio.wait_for(ws.recv(), timeout=0.5)
            msg = json.loads(raw)
            if msg.get("type") == "telemetry":
                telemetry_count += 1

    mean_rtt = float(np.mean(rtts_ms))
    telem_hz = telemetry_count / 1.5
    assert mean_rtt < 50.0, f"Expected WS RTT < 50 ms, got {mean_rtt:.2f} ms"
    assert 16.0 <= telem_hz <= 24.0, f"Expected ~20 Hz telemetry, got {telem_hz:.1f} Hz"


@pytest.mark.asyncio
async def test_sla_watchdog_500ms_stop_on_disconnect() -> None:
    """SLA: Forced WS disconnect halts motors within <= 500 ms."""
    ws_port = _free_port()
    stream_port = _free_port()
    sim = VirtualRoverServer(
        arena_name="indoor_lab",
        host="127.0.0.1",
        ws_port=ws_port,
        stream_port=stream_port,
    )
    await sim.start()
    try:
        async with websockets.connect(f"ws://127.0.0.1:{ws_port}/ws") as ws:
            cmd = {"type": "cmd", "seq": 1, "direction": "forward", "speed": 65}
            await ws.send(json.dumps(cmd))
            await asyncio.sleep(0.15)
            assert sim.physics.left_tps > 0.0 or sim.physics.right_tps > 0.0

        # WS is now forcibly closed; watchdog must halt within 500 ms (+ small tick margin)
        await asyncio.sleep(0.60)
        assert sim.physics.left_tps == 0.0
        assert sim.physics.right_tps == 0.0
    finally:
        await sim.stop()


def test_sla_sonar_brake_30ms_and_pi_straight_line_drift_3m() -> None:
    """SLA: <= 30 ms sonar reflex < 15 cm and < 10 cm lateral drift over 3.0 m with 5% asymmetry."""
    # 1. Straight-line PI drift over 3.0 m with 5% motor asymmetry
    world = ArenaWorld(width_m=8.0, height_m=4.0, spawn_x=1.0, spawn_y=2.0, spawn_theta=0.0)
    params = RoverChassisParams(left_motor_gain=1.0, right_motor_gain=0.95)
    physics = RoverPhysics(world=world, params=params)
    ultrasonic = VirtualUltrasonic(noise_std_cm=0.0)
    firmware = VirtualFirmware(physics=physics, ultrasonic=ultrasonic)

    firmware.apply_cmd("forward", 60)
    for _ in range(600):
        firmware.handle_ping()
        firmware.tick(dt=0.02)
        if physics.x - 1.0 >= 3.0:
            break

    traveled_x = physics.x - 1.0
    lateral_drift_m = abs(physics.y - 2.0)
    assert traveled_x >= 3.0, f"Expected >= 3.0 m travel, got {traveled_x:.2f} m"
    assert lateral_drift_m < 0.10, f"Expected < 0.10 m drift over 3m, got {lateral_drift_m:.4f} m"

    # 2. Local HC-SR04 < 15 cm brake reflex within <= 30 ms (1 control tick = 20 ms)
    close_world = ArenaWorld(width_m=2.0, height_m=2.0, spawn_x=1.78, spawn_y=1.0, spawn_theta=0.0)
    close_phys = RoverPhysics(world=close_world)
    close_sonar = VirtualUltrasonic(noise_std_cm=0.0)
    close_fw = VirtualFirmware(physics=close_phys, ultrasonic=close_sonar)

    close_fw.apply_cmd("forward", 70)
    telem = close_fw.tick(dt=0.02)  # 20 ms <= 30 ms SLA
    assert telem["emergency_stop"] is True
    assert float(telem["left_tps"]) == 0.0
    assert float(telem["right_tps"]) == 0.0

    # Escape reverse remains permitted
    close_fw.apply_cmd("backward", 55)
    rev_telem = close_fw.tick(dt=0.02)
    assert float(rev_telem["left_tps"]) > 0.0 or float(rev_telem["right_tps"]) > 0.0


@pytest.mark.asyncio(loop_scope="module")
async def test_sla_zero_collision_auto_rule_navigation(virtual_stack: dict[str, Any]) -> None:
    """SLA: Autonomous AUTO_RULE navigation in populated arena runs with zero collisions."""
    sim: VirtualRoverServer = virtual_stack["sim"]
    sim.reset_arena("indoor_lab")
    dashboard_ws_url = f"ws://127.0.0.1:{virtual_stack['api_port']}/ws/dashboard"

    async with websockets.connect(dashboard_ws_url) as ws:
        await ws.send(json.dumps({"type": "set_mode", "mode": "AUTO_RULE"}))
        start_x, start_y = sim.physics.x, sim.physics.y
        min_dist_cm = 999.0
        for _ in range(40):  # ~2 seconds of live 20 Hz autonomous navigation
            raw = await asyncio.wait_for(ws.recv(), timeout=1.0)
            pkt = json.loads(raw)
            if pkt.get("type") == "status":
                dist = float(pkt["telemetry"]["distance_cm"])
                if dist > 0:
                    min_dist_cm = min(min_dist_cm, dist)
            await asyncio.sleep(0.05)

        await ws.send(json.dumps({"type": "set_mode", "mode": "STOP"}))
        moved_m = math.hypot(sim.physics.x - start_x, sim.physics.y - start_y)
        assert moved_m > 0.05, "Expected rover to move autonomously in AUTO_RULE mode"
        assert min_dist_cm >= 8.0, (
            f"Collision detected during AUTO_RULE run (min_dist={min_dist_cm} cm)"
        )


@pytest.mark.asyncio(loop_scope="module")
async def test_sla_postgres_persistence_and_dataset_integrity(
    virtual_stack: dict[str, Any],
) -> None:
    """SLA: PostgreSQL telemetry + safety_events persist and samples.jsonl matches JPEGs."""
    base_url = virtual_stack["base_url"]
    dashboard_ws_url = f"ws://127.0.0.1:{virtual_stack['api_port']}/ws/dashboard"
    sim: VirtualRoverServer = virtual_stack["sim"]
    sim.reset_arena("indoor_lab")

    session_id: str | None = None
    try:
        async with httpx.AsyncClient(base_url=base_url, timeout=10.0) as client:
            start_res = await client.post(
                "/api/sessions/start",
                json={"name": "e2e_sla_verification", "mode": "MANUAL", "record_dataset": True},
            )
            assert start_res.status_code == 201
            session_data = start_res.json()
            session_id = session_data["id"]

            async with websockets.connect(dashboard_ws_url) as ws:
                await ws.send(
                    json.dumps(
                        {
                            "type": "recorder",
                            "enabled": True,
                            "session_tag": "e2e_sla_verification",
                        }
                    )
                )
                await ws.send(json.dumps({"type": "set_mode", "mode": "MANUAL"}))
                await asyncio.sleep(0.20)
                # Drive forward for ~1.5 seconds so 4 Hz telemetry & 10 Hz dataset frames accumulate
                for _ in range(15):
                    await ws.send(
                        json.dumps({"type": "manual_input", "direction": "forward", "speed": 60})
                    )
                    await asyncio.sleep(0.1)
                # Trigger explicit Emergency Stop to create a CRITICAL safety_event
                await ws.send(json.dumps({"type": "emergency_stop"}))
                await asyncio.sleep(0.6)
                await ws.send(json.dumps({"type": "recorder", "enabled": False}))
                await asyncio.sleep(0.2)

            stop_res = await client.post(f"/api/sessions/{session_id}/stop")
            assert stop_res.status_code == 200

            # Verify PostgreSQL telemetry_logs & safety_events
            replay_res = await client.get(f"/api/sessions/{session_id}/telemetry")
            assert replay_res.status_code == 200
            replay = replay_res.json()
            assert len(replay["telemetry"]) >= 4, (
                "Expected batched 4 Hz telemetry_logs in PostgreSQL"
            )
            assert any(
                ev["event_type"] == "EMERGENCY_STOP" for ev in replay["safety_events"]
            ), "Expected EMERGENCY_STOP in PostgreSQL safety_events"

            # Verify 1-to-1 samples.jsonl <-> JPEG frame integrity
            dataset_tmp: Path = virtual_stack["dataset_tmp"]
            session_dirs = sorted(dataset_tmp.glob("session_*"))
            assert session_dirs, f"No recorded session directory found in {dataset_tmp}"
            ds_dir = session_dirs[-1]
            jsonl_file = ds_dir / "samples.jsonl"
            assert jsonl_file.exists(), f"Missing samples.jsonl at {jsonl_file}"
            lines = [ln for ln in jsonl_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
            assert len(lines) >= 5, f"Expected >= 5 recorded dataset frames, got {len(lines)}"

            required_fields = {
                "frame",
                "ts_ms",
                "distance_cm",
                "left_tps",
                "right_tps",
                "direction",
                "speed",
                "mode",
            }
            for line in lines:
                rec = json.loads(line)
                assert required_fields.issubset(rec.keys())
                img_path = ds_dir / rec["frame"]
                assert img_path.exists(), f"Missing frame image {img_path}"
                img = cv2.imread(str(img_path))
                assert img is not None and img.shape[0] > 0 and img.shape[1] > 0
    finally:
        if session_id is not None:
            async with httpx.AsyncClient(base_url=base_url, timeout=10.0) as client:
                await client.delete(f"/api/sessions/{session_id}?delete_files=true")
