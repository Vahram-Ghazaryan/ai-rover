"""Async HTTP multipart MJPEG reader with single-slot latest-frame buffering."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections import deque

import cv2
import httpx
import numpy as np

from app.core.state import RoverState

logger = logging.getLogger(__name__)

JPEG_SOI = b"\xff\xd8"
JPEG_EOI = b"\xff\xd9"
MAX_BUFFER_BYTES = 2 * 1024 * 1024  # 2 MiB safety cap against malformed streams


class VideoReceiver:
    """Pulls MJPEG frames from the rover and overwrites RoverState.latest_frame."""

    def __init__(
        self,
        state: RoverState,
        host: str,
        port: int,
        path: str = "/stream",
        min_backoff_s: float = 0.5,
        max_backoff_s: float = 2.0,
    ) -> None:
        self.state = state
        self.url = f"http://{host}:{port}{path}"
        self.min_backoff_s = min_backoff_s
        self.max_backoff_s = max_backoff_s

        self._running = False
        self._task: asyncio.Task[None] | None = None
        self._frame_times: deque[float] = deque(maxlen=30)

    def start(self) -> None:
        """Start the background MJPEG reader task."""
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._run_loop(), name="video_receiver")

    async def stop(self) -> None:
        """Stop the background MJPEG reader task."""
        self._running = False
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    def _compute_fps(self, now: float) -> float:
        self._frame_times.append(now)
        if len(self._frame_times) < 2:
            return 0.0
        elapsed = self._frame_times[-1] - self._frame_times[0]
        if elapsed <= 0:
            return 0.0
        return (len(self._frame_times) - 1) / elapsed

    def _process_jpeg(self, jpg_bytes: bytes) -> None:
        arr = np.frombuffer(jpg_bytes, dtype=np.uint8)
        frame_bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if frame_bgr is None:
            return
        now = time.monotonic()
        fps = self._compute_fps(now)
        self.state.update_raw_frame(frame_bgr, jpg_bytes, fps, timestamp=now)

    async def _stream_once(self, client: httpx.AsyncClient) -> None:
        buffer = bytearray()
        async with client.stream("GET", self.url) as response:
            response.raise_for_status()
            async for chunk in response.aiter_bytes():
                if not self._running:
                    return
                buffer.extend(chunk)

                # Extract all complete JPEGs, keeping only the newest to avoid lag
                latest_jpg: bytes | None = None
                while True:
                    start = buffer.find(JPEG_SOI)
                    if start == -1:
                        buffer.clear()
                        break
                    if start > 0:
                        del buffer[:start]
                    end = buffer.find(JPEG_EOI, 2)
                    if end == -1:
                        break
                    latest_jpg = bytes(buffer[: end + 2])
                    del buffer[: end + 2]

                if len(buffer) > MAX_BUFFER_BYTES:
                    # Trim stale partial data if stream is corrupted
                    del buffer[: len(buffer) - MAX_BUFFER_BYTES // 2]

                if latest_jpg is not None:
                    self._process_jpeg(latest_jpg)

    async def _run_loop(self) -> None:
        backoff = self.min_backoff_s
        timeout = httpx.Timeout(connect=3.0, read=5.0, write=3.0, pool=3.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            while self._running:
                try:
                    await self._stream_once(client)
                    backoff = self.min_backoff_s
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    logger.debug("VideoReceiver stream error (%s): %s", self.url, exc)
                    if not self._running:
                        break
                    await asyncio.sleep(backoff)
                    backoff = min(self.max_backoff_s, backoff * 2.0)
