"""10 Hz synchronized DatasetLogger (320x240 JPEG + samples.jsonl) linked to PostgreSQL."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import BACKEND_DIR
from app.core.state import RoverState
from app.db.repositories import update_db_session_recording

logger = logging.getLogger(__name__)

TARGET_WIDTH = 320
TARGET_HEIGHT = 240
ACTION_LABELS = ("forward", "left", "right", "backward", "stop")


def resolve_datasets_root(output_dir: str | Path) -> Path:
    """Resolve datasets output directory relative to backend/ when not absolute."""
    p = Path(output_dir)
    if p.is_absolute():
        return p
    return (BACKEND_DIR / p).resolve()


def _write_sample_sync(
    jpg_path: Path,
    manifest_path: Path,
    frame_bgr: np.ndarray,
    record: dict[str, Any],
    jpeg_quality: int = 90,
) -> None:
    """Resize frame to 320x240 if needed, write JPEG, and append JSONL record."""
    if frame_bgr.shape[1] != TARGET_WIDTH or frame_bgr.shape[0] != TARGET_HEIGHT:
        out_frame = cv2.resize(frame_bgr, (TARGET_WIDTH, TARGET_HEIGHT))
    else:
        out_frame = frame_bgr

    ok, buf = cv2.imencode(".jpg", out_frame, [cv2.IMWRITE_JPEG_QUALITY, jpeg_quality])
    if not ok:
        raise RuntimeError(f"Failed to JPEG-encode frame for {jpg_path}")

    jpg_path.write_bytes(buf.tobytes())
    with manifest_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record) + "\n")


def compute_dataset_summary(dataset_path: str | Path) -> dict[str, Any]:
    """Compute total sample count and action distribution for a recorded dataset."""
    root = resolve_datasets_root(dataset_path)
    manifest_path = root / "samples.jsonl"
    counts: dict[str, int] = {label: 0 for label in ACTION_LABELS}
    total = 0

    if manifest_path.exists():
        with manifest_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    continue
                total += 1
                direction = str(item.get("direction", "stop")).lower()
                if direction in counts:
                    counts[direction] += 1
                else:
                    counts[direction] = counts.get(direction, 0) + 1

    percentages = {
        k: round((v / total) * 100.0, 1) if total > 0 else 0.0 for k, v in counts.items()
    }
    return {
        "dataset_path": str(dataset_path),
        "total_samples": total,
        "action_counts": counts,
        "action_percentages": percentages,
    }


class DatasetLogger:
    """Captures 10 Hz synchronized JPEG frames + samples.jsonl for Phase 2/3 training."""

    def __init__(
        self,
        state: RoverState,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        output_dir: str | Path = "../ml/datasets",
        sample_hz: int = 10,
        jpeg_quality: int = 90,
    ) -> None:
        self.state = state
        self.session_factory = session_factory
        self.output_root = resolve_datasets_root(output_dir)
        self.sample_hz = max(1, sample_hz)
        self.jpeg_quality = jpeg_quality

        self._running = False
        self._task: asyncio.Task[None] | None = None

        self._recording = False
        self._session_dir: Path | None = None
        self._frames_dir: Path | None = None
        self._manifest_path: Path | None = None
        self._frame_idx: int = 0
        self._last_recorded_direction: str | None = None
        self._linked_session_id: uuid.UUID | None = None

    @property
    def is_recording(self) -> bool:
        return self._recording

    @property
    def current_dataset_dir(self) -> Path | None:
        return self._session_dir

    def start(self) -> None:
        """Start the 10 Hz background sampler task."""
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._run_loop(), name="dataset_logger")

    async def stop(self) -> None:
        """Stop recording (if active) and cancel the background task."""
        await self.stop_recording()
        self._running = False
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def start_recording(
        self,
        session_id: uuid.UUID | None = None,
        session_tag: str | None = None,
    ) -> Path:
        """Create session_YYYYMMDD_HHMMSS/frames/ directory and begin recording."""
        if self._recording and self._session_dir is not None:
            return self._session_dir

        stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
        folder_name = f"session_{stamp}"
        session_dir = self.output_root / folder_name
        # Ensure uniqueness if two recordings start in the same second
        suffix = 1
        while session_dir.exists():
            session_dir = self.output_root / f"{folder_name}_{suffix}"
            suffix += 1

        frames_dir = session_dir / "frames"
        frames_dir.mkdir(parents=True, exist_ok=True)
        manifest_path = session_dir / "samples.jsonl"
        manifest_path.touch(exist_ok=True)

        self._session_dir = session_dir
        self._frames_dir = frames_dir
        self._manifest_path = manifest_path
        self._frame_idx = 0
        self._last_recorded_direction = None
        self._linked_session_id = session_id or self.state.get_session_info().session_id
        self._recording = True

        self.state.set_session(
            session_id=self._linked_session_id,
            recorder_enabled=True,
            recorder_tag=session_tag,
        )

        # Store relative path when inside ml/datasets, or full path
        rel_path = f"../ml/datasets/{session_dir.name}"
        if self.session_factory is not None and self._linked_session_id is not None:
            with contextlib.suppress(Exception):
                await update_db_session_recording(
                    self.session_factory,
                    self._linked_session_id,
                    dataset_path=rel_path,
                    recorded_frames=0,
                )

        logger.info("DatasetLogger started recording into %s", session_dir)
        return session_dir

    async def stop_recording(self) -> int:
        """Stop capturing samples and persist final recorded_frames count."""
        was_recording = self._recording
        self._recording = False
        final_count = self._frame_idx
        self.state.set_session(recorder_enabled=False)

        if (
            was_recording
            and self.session_factory is not None
            and self._linked_session_id is not None
        ):
            with contextlib.suppress(Exception):
                await update_db_session_recording(
                    self.session_factory,
                    self._linked_session_id,
                    recorded_frames=final_count,
                )
        return final_count

    async def sample_once(self) -> bool:
        """Capture one synchronized frame + telemetry sample if recording is active."""
        if not self._recording or self._frames_dir is None or self._manifest_path is None:
            return False

        frame_bgr, _ = self.state.get_raw_frame()
        if frame_bgr is None:
            return False

        cmd = self.state.get_last_command()
        direction = str(cmd.get("direction", "stop")).lower()
        speed = int(cmd.get("speed", 0))

        # Skip consecutive idle "stop" samples (only record initial transition into "stop")
        if direction == "stop" and self._last_recorded_direction == "stop":
            return False

        telemetry = self.state.get_telemetry()
        mode = self.state.mode
        self._frame_idx += 1
        frame_rel = f"frames/{self._frame_idx:06d}.jpg"
        jpg_path = self._frames_dir / f"{self._frame_idx:06d}.jpg"

        record = {
            "frame": frame_rel,
            "ts_ms": telemetry.ts_ms,
            "distance_cm": round(telemetry.distance_cm, 2),
            "left_tps": round(telemetry.left_tps, 2),
            "right_tps": round(telemetry.right_tps, 2),
            "direction": direction,
            "speed": speed,
            "mode": mode,
        }

        await asyncio.to_thread(
            _write_sample_sync,
            jpg_path,
            self._manifest_path,
            frame_bgr.copy(),
            record,
            self.jpeg_quality,
        )
        self._last_recorded_direction = direction
        total_frames = self.state.increment_recorded_frames(1)

        if (
            self.session_factory is not None
            and self._linked_session_id is not None
            and total_frames % 10 == 0
        ):
            with contextlib.suppress(Exception):
                await update_db_session_recording(
                    self.session_factory,
                    self._linked_session_id,
                    recorded_frames=total_frames,
                )
        return True

    async def _run_loop(self) -> None:
        interval = 1.0 / self.sample_hz
        while self._running:
            try:
                await self.sample_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.exception("Error in DatasetLogger loop: %s", exc)
            await asyncio.sleep(interval)
