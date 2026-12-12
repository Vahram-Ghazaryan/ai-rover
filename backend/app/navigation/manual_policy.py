"""Manual operator driving policy with throttle cap and staleness watchdog."""

from __future__ import annotations

import threading
import time

from app.navigation.base import BaseNavigationPolicy, ControlAction, Observation

VALID_DIRECTIONS = frozenset({"forward", "backward", "left", "right", "stop"})


class ManualPolicy(BaseNavigationPolicy):
    """Translates dashboard manual inputs into scaled ControlActions."""

    def __init__(
        self,
        max_throttle: int = 100,
        stale_timeout_s: float = 0.5,
    ) -> None:
        self._lock = threading.Lock()
        self._direction: str = "stop"
        self._speed: int = 0
        self._max_throttle: int = max(30, min(100, int(max_throttle)))
        self._stale_timeout_s = stale_timeout_s
        self._last_input_ts: float = 0.0

    def set_max_throttle(self, max_throttle: int) -> None:
        """Update dashboard max throttle cap (clamped to 30..100%)."""
        with self._lock:
            self._max_throttle = max(30, min(100, int(max_throttle)))

    def set_input(self, direction: str, speed: int) -> None:
        """Record latest manual command from the operator dashboard."""
        clean_dir = direction.lower().strip()
        if clean_dir not in VALID_DIRECTIONS:
            clean_dir = "stop"
        clean_speed = max(0, min(100, int(speed)))
        with self._lock:
            self._direction = clean_dir
            self._speed = clean_speed
            self._last_input_ts = time.monotonic()

    def reset(self) -> None:
        with self._lock:
            self._direction = "stop"
            self._speed = 0
            self._last_input_ts = 0.0

    def compute_action(self, obs: Observation) -> ControlAction:
        with self._lock:
            direction = self._direction
            speed = self._speed
            max_throttle = self._max_throttle
            last_ts = self._last_input_ts

        if direction == "stop" or speed <= 0:
            return ControlAction(direction="stop", speed=0)

        if last_ts <= 0.0 or (time.monotonic() - last_ts) > self._stale_timeout_s:
            return ControlAction(direction="stop", speed=0)

        scaled_speed = max(0, min(100, int(round(speed * max_throttle / 100.0))))
        if scaled_speed == 0:
            return ControlAction(direction="stop", speed=0)
        return ControlAction(direction=direction, speed=scaled_speed)
