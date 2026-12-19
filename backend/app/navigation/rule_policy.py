"""Phase 1 RuleBasedYoloPolicy: YOLOv8 + HC-SR04 ultrasonic sensor fusion."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass

from typing import TYPE_CHECKING

from app.core.state import RoverState
from app.navigation.base import BaseNavigationPolicy, ControlAction, Observation

if TYPE_CHECKING:
    from app.navigation.odometry_mapper import OdometryMapper


@dataclass(slots=True)
class ZoneMetrics:
    """Aggregated obstacle proximity and density for a single horizontal sector."""

    max_proximity: float = 0.0
    density_score: float = 0.0
    count: int = 0


class RuleBasedYoloPolicy(BaseNavigationPolicy):
    """4-tier stateful obstacle avoidance fusing YOLOv8 boxes with HC-SR04 range."""

    REVERSE_DURATION_S = 0.400
    PIVOT_DURATION_S = 0.450
    CAUTION_HOLD_S = 0.600
    HYSTERESIS_MARGIN = 0.20

    def __init__(
        self,
        state: RoverState | None = None,
        mapper: OdometryMapper | None = None,
        safe_stop_cm: float = 20.0,
        caution_cm: float = 40.0,
        default_cruise_speed: int = 60,
        confidence_threshold: float = 0.45,
        default_frame_width: int = 320,
        default_frame_height: int = 240,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._state = state
        self._mapper = mapper
        self._safe_stop_cm = safe_stop_cm
        self._caution_cm = caution_cm
        self._default_cruise_speed = default_cruise_speed
        self._confidence_threshold = confidence_threshold
        self._default_frame_width = default_frame_width
        self._default_frame_height = default_frame_height
        self._clock = clock

        # Rule 1 escape state machine ("idle" | "reverse" | "pivot")
        self._escape_phase: str = "idle"
        self._escape_phase_until: float = 0.0
        self._escape_pivot_dir: str = "left"

        # Rule 2 anti-oscillation & wall-clearance commitment state
        self._last_caution_dir: str | None = None
        self._caution_hold_until: float = 0.0
        self._caution_turn_until: float = 0.0

        # Stall detection against walls/corners
        self._last_action_dir: str = "stop"
        self._stall_since: float | None = None

    def reset(self) -> None:
        """Reset escape state machine and hysteresis on mode transitions."""
        self._escape_phase = "idle"
        self._escape_phase_until = 0.0
        self._escape_pivot_dir = "left"
        self._last_caution_dir = None
        self._caution_hold_until = 0.0
        self._caution_turn_until = 0.0
        self._last_action_dir = "stop"
        self._stall_since = None

    def _get_thresholds(self) -> tuple[float, float, int, float]:
        if self._state is not None:
            params = self._state.get_runtime_params()
            safe_stop = float(params.get("safe_stop_cm", self._safe_stop_cm))
            caution = float(params.get("caution_cm", self._caution_cm))
            cruise = int(params.get("default_cruise_speed", self._default_cruise_speed))
            conf = float(params.get("yolo_conf", self._confidence_threshold))
            return safe_stop, max(safe_stop + 1.0, caution), max(40, min(100, cruise)), conf
        return (
            self._safe_stop_cm,
            max(self._safe_stop_cm + 1.0, self._caution_cm),
            max(40, min(100, self._default_cruise_speed)),
            self._confidence_threshold,
        )

    def _analyze_zones(
        self,
        obs: Observation,
        conf_threshold: float,
    ) -> dict[str, ZoneMetrics]:
        if obs.frame_bgr is not None and obs.frame_bgr.ndim >= 2:
            frame_h, frame_w = obs.frame_bgr.shape[:2]
        else:
            frame_w = self._default_frame_width
            frame_h = self._default_frame_height

        frame_w = max(1, frame_w)
        frame_h = max(1, frame_h)

        left_bound = 0.33 * frame_w
        right_bound = 0.67 * frame_w
        sectors: dict[str, tuple[float, float]] = {
            "left": (0.0, left_bound),
            "center": (left_bound, right_bound),
            "right": (right_bound, float(frame_w)),
        }
        metrics: dict[str, ZoneMetrics] = {
            "left": ZoneMetrics(),
            "center": ZoneMetrics(),
            "right": ZoneMetrics(),
        }

        for det in obs.detections:
            conf = float(det.get("conf", 0.0))
            if conf < conf_threshold:
                continue
            bbox = det.get("bbox_xyxy")
            if not bbox or len(bbox) < 4:
                continue
            x1, _y1, x2, y2 = (float(v) for v in bbox[:4])
            x1 = max(0.0, min(float(frame_w), x1))
            x2 = max(x1, min(float(frame_w), x2))
            proximity = max(0.0, min(1.0, y2 / float(frame_h)))

            for zone_name, (zx1, zx2) in sectors.items():
                overlap = max(0.0, min(x2, zx2) - max(x1, zx1))
                if overlap <= 0.0:
                    continue
                zone_width = max(1.0, zx2 - zx1)
                overlap_ratio = min(1.0, overlap / zone_width)
                zm = metrics[zone_name]
                zm.count += 1
                if proximity > zm.max_proximity:
                    zm.max_proximity = proximity
                zm.density_score += proximity * overlap_ratio

        return metrics

    def _choose_clearer_side(
        self,
        zones: dict[str, ZoneMetrics],
        now: float,
        use_hysteresis: bool,
    ) -> str:
        left_score = zones["left"].max_proximity + 0.5 * zones["left"].density_score
        right_score = zones["right"].max_proximity + 0.5 * zones["right"].density_score

        if (
            use_hysteresis
            and self._last_caution_dir is not None
            and now < self._caution_hold_until
        ):
            if (
                self._last_caution_dir == "left"
                and (left_score - right_score) <= self.HYSTERESIS_MARGIN
            ):
                return "left"
            if (
                self._last_caution_dir == "right"
                and (right_score - left_score) <= self.HYSTERESIS_MARGIN
            ):
                return "right"

        if abs(left_score - right_score) <= 0.05:
            if self._mapper is not None:
                map_dir, left_clr, right_clr = self._mapper.get_clearer_direction()
                if abs(left_clr - right_clr) > 0.15:
                    chosen = map_dir
                else:
                    chosen = self._last_caution_dir or map_dir
            else:
                chosen = self._last_caution_dir or "left"
        else:
            chosen = "left" if left_score < right_score else "right"

        if use_hysteresis:
            self._last_caution_dir = chosen
            self._caution_hold_until = now + self.CAUTION_HOLD_S
        return chosen

    def compute_action(self, obs: Observation) -> ControlAction:
        now = self._clock()
        safe_stop_cm, caution_cm, cruise_speed, conf_threshold = self._get_thresholds()
        zones = self._analyze_zones(obs, conf_threshold)

        # Continue active Rule 1 timed escape maneuver if in progress
        if self._escape_phase == "reverse":
            if now < self._escape_phase_until:
                self._last_action_dir = "backward"
                return ControlAction(direction="backward", speed=45)
            # Transition from reverse -> pivot toward clearer side
            self._escape_pivot_dir = self._choose_clearer_side(zones, now, use_hysteresis=False)
            self._escape_phase = "pivot"
            self._escape_phase_until = now + self.PIVOT_DURATION_S
            self._last_action_dir = self._escape_pivot_dir
            return ControlAction(direction=self._escape_pivot_dir, speed=55)

        if self._escape_phase == "pivot":
            if now < self._escape_phase_until:
                self._last_action_dir = self._escape_pivot_dir
                return ControlAction(direction=self._escape_pivot_dir, speed=55)
            self._escape_phase = "idle"

        # Detect encoder stall while commanding forward (e.g. grazing wall/corner)
        is_stalled = False
        if self._last_action_dir == "forward" and obs.left_tps < 1.0 and obs.right_tps < 1.0:
            if self._stall_since is None:
                self._stall_since = now
            elif (now - self._stall_since) >= 0.40:
                is_stalled = True
        else:
            self._stall_since = None

        # Rule 1 — Critical Ultrasonic Reflex or Stall
        if obs.emergency_stop or obs.distance_cm < safe_stop_cm or is_stalled:
            self._escape_phase = "reverse"
            self._escape_phase_until = now + self.REVERSE_DURATION_S
            self._last_caution_dir = None
            self._caution_turn_until = 0.0
            self._stall_since = None
            self._last_action_dir = "backward"
            return ControlAction(direction="backward", speed=45)

        # Rule 2 — Caution Zone (ultrasonic caution, close center obstacle, or committed wall turn)
        in_caution = obs.distance_cm < caution_cm or zones["center"].max_proximity > 0.75
        holding_wall_turn = (
            self._last_caution_dir is not None
            and now < self._caution_turn_until
            and obs.distance_cm < (caution_cm + 25.0)
        )
        if in_caution or holding_wall_turn:
            turn_dir = self._choose_clearer_side(zones, now, use_hysteresis=True)
            if in_caution and now >= self._caution_turn_until:
                self._caution_turn_until = now + 0.55
            self._last_action_dir = turn_dir
            return ControlAction(direction=turn_dir, speed=50)

        # Clear caution hysteresis once out of caution zone and turn committed
        self._last_caution_dir = None
        self._caution_turn_until = 0.0

        # Rule 3 — Side Grazing Obstacle (Left or Right obstacle with p > 0.80)
        left_p = zones["left"].max_proximity
        right_p = zones["right"].max_proximity
        if left_p > 0.80 or right_p > 0.80:
            if left_p >= right_p:
                self._last_action_dir = "right"
                return ControlAction(direction="right", speed=40)
            self._last_action_dir = "left"
            return ControlAction(direction="left", speed=40)

        # Rule 4 — Clear Corridor (linearly taper cruise_speed -> 40 in [caution_cm, 70 cm))
        if obs.distance_cm < 70.0 and 70.0 > caution_cm:
            ratio = max(0.0, min(1.0, (obs.distance_cm - caution_cm) / (70.0 - caution_cm)))
            tapered_speed = int(round(40 + (cruise_speed - 40) * ratio))
            self._last_action_dir = "forward"
            return ControlAction(direction="forward", speed=tapered_speed)

        self._last_action_dir = "forward"
        return ControlAction(direction="forward", speed=cruise_speed)
