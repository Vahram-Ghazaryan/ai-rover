"""Tests for ROV-012: 10 Hz synchronized DatasetLogger (JPEG + samples.jsonl)."""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from app.core.state import RoverState
from app.recorder.dataset_logger import DatasetLogger, compute_dataset_summary


@pytest.mark.asyncio
async def test_dataset_logger_1to1_jpeg_and_jsonl_integrity(tmp_path: Path) -> None:
    """Recorded samples produce 1-to-1 320x240 JPEGs and valid samples.jsonl + summary."""
    state = RoverState()
    logger = DatasetLogger(state=state, output_dir=tmp_path, sample_hz=10)

    # Provide a 640x480 frame to verify automatic resize to 320x240
    raw_frame = np.full((480, 640, 3), 110, dtype=np.uint8)
    _, raw_buf = cv2.imencode(".jpg", raw_frame)
    state.update_raw_frame(raw_frame, raw_buf.tobytes(), fps=25.0)
    state.set_mode("MANUAL")

    session_dir = await logger.start_recording(session_tag="test_run")
    assert session_dir.exists()
    assert (session_dir / "frames").is_dir()

    actions = [
        ("forward", 60),
        ("forward", 60),
        ("left", 50),
        ("right", 50),
        ("backward", 45),
        ("stop", 0),
    ]
    for idx, (direction, speed) in enumerate(actions):
        state.update_telemetry(
            {
                "ts_ms": 1000 + idx * 100,
                "distance_cm": 50.0 + idx,
                "left_tps": 20.0,
                "right_tps": 21.0,
                "emergency_stop": False,
                "wifi_rssi": -55,
            }
        )
        state.set_last_command(direction, speed)
        recorded = await logger.sample_once()
        assert recorded is True

    final_count = await logger.stop_recording()
    assert final_count == len(actions)
    assert state.get_session_info().recorder_enabled is False
    assert state.get_session_info().recorded_frames == len(actions)

    manifest_text = (session_dir / "samples.jsonl").read_text(encoding="utf-8").strip()
    manifest_lines = manifest_text.splitlines()
    assert len(manifest_lines) == len(actions)

    required_keys = {
        "frame",
        "ts_ms",
        "distance_cm",
        "left_tps",
        "right_tps",
        "direction",
        "speed",
        "mode",
    }
    for line in manifest_lines:
        rec = json.loads(line)
        assert required_keys.issubset(rec.keys())
        img_path = session_dir / rec["frame"]
        assert img_path.exists()
        img = cv2.imread(str(img_path))
        assert img is not None
        assert img.shape == (240, 320, 3)

    summary = compute_dataset_summary(session_dir)
    assert summary["total_samples"] == 6
    assert summary["action_counts"]["forward"] == 2
    assert summary["action_counts"]["left"] == 1
    assert summary["action_counts"]["right"] == 1
    assert summary["action_counts"]["backward"] == 1
    assert summary["action_counts"]["stop"] == 1


@pytest.mark.asyncio
async def test_dataset_logger_skips_consecutive_idle_stop_frames(tmp_path: Path) -> None:
    """Sitting idle with 'stop' for 10s (100 ticks) records only 1 transition sample."""
    state = RoverState()
    logger = DatasetLogger(state=state, output_dir=tmp_path, sample_hz=10)

    raw_frame = np.full((240, 320, 3), 90, dtype=np.uint8)
    _, raw_buf = cv2.imencode(".jpg", raw_frame)
    state.update_raw_frame(raw_frame, raw_buf.tobytes(), fps=20.0)
    state.set_last_command("stop", 0)

    session_dir = await logger.start_recording(session_tag="idle_stop_test")
    recorded_count = 0
    for i in range(100):
        state.update_telemetry({"ts_ms": i * 100, "distance_cm": 120.0})
        if await logger.sample_once():
            recorded_count += 1

    await logger.stop_recording()
    assert recorded_count == 1
    lines = (session_dir / "samples.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["direction"] == "stop"
