"""Unified navigation policy interface shared across Manual, Rule, CNN, and RL modes."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

import numpy as np


@dataclass(slots=True)
class Observation:
    """Sensor and vision snapshot passed into every navigation policy."""

    frame_bgr: np.ndarray | None
    detections: list[dict[str, Any]] = field(default_factory=list)
    distance_cm: float = 0.0
    left_tps: float = 0.0
    right_tps: float = 0.0
    emergency_stop: bool = False


@dataclass(slots=True)
class ControlAction:
    """Unified motor command supporting discrete or differential drive."""

    direction: str = "stop"  # "forward" | "backward" | "left" | "right" | "stop"
    speed: int = 0  # 0..100
    left_speed: int | None = None  # -100..100
    right_speed: int | None = None  # -100..100

    @property
    def is_differential(self) -> bool:
        return self.left_speed is not None and self.right_speed is not None


class BaseNavigationPolicy(ABC):
    """Abstract base class for all rover driving policies."""

    @abstractmethod
    def compute_action(self, obs: Observation) -> ControlAction:
        """Compute the next ControlAction from the current Observation."""
        ...

    def reset(self) -> None:
        """Reset any internal policy state on mode transitions."""
        return None
