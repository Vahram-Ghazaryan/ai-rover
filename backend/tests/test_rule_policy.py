"""Tests for ROV-010: Phase 1 RuleBasedYoloPolicy (YOLOv8 + HC-SR04 sensor fusion)."""

from __future__ import annotations

import math

import numpy as np
from rover_sim.arenas import build_indoor_lab_arena
from rover_sim.firmware_logic import VirtualFirmware
from rover_sim.physics import RoverPhysics
from rover_sim.sensors import VirtualUltrasonic

from app.core.state import RoverState
from app.navigation.base import Observation
from app.navigation.rule_policy import RuleBasedYoloPolicy


class _FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _obs(
    distance_cm: float = 120.0,
    detections: list[dict] | None = None,
    emergency_stop: bool = False,
) -> Observation:
    frame = np.zeros((240, 320, 3), dtype=np.uint8)
    return Observation(
        frame_bgr=frame,
        detections=detections or [],
        distance_cm=distance_cm,
        left_tps=30.0,
        right_tps=30.0,
        emergency_stop=emergency_stop,
    )


def test_rule_1_critical_ultrasonic_reverse_then_pivot_state_machine() -> None:
    clock = _FakeClock()
    policy = RuleBasedYoloPolicy(clock=clock)

    # Obstacle on the left side, right side is clear -> pivot should pick "right"
    left_det = [{"class": "Rock/Obstacle", "conf": 0.90, "bbox_xyxy": [10, 80, 90, 210]}]

    # Trigger Rule 1 (< 20 cm)
    a1 = policy.compute_action(_obs(distance_cm=14.0, detections=left_det, emergency_stop=True))
    assert a1.direction == "backward"
    assert a1.speed == 45

    # Still inside 400 ms reverse window even if distance recovers slightly
    clock.advance(0.25)
    a2 = policy.compute_action(_obs(distance_cm=25.0, detections=left_det, emergency_stop=False))
    assert a2.direction == "backward"
    assert a2.speed == 45

    # After 400 ms reverse completes -> transition to 450 ms pivot toward clearer side ("right")
    clock.advance(0.20)
    a3 = policy.compute_action(_obs(distance_cm=25.0, detections=left_det))
    assert a3.direction == "right"
    assert a3.speed == 55

    # Still inside 450 ms pivot window
    clock.advance(0.30)
    a4 = policy.compute_action(_obs(distance_cm=80.0, detections=[]))
    assert a4.direction == "right"
    assert a4.speed == 55

    # After 450 ms pivot completes -> back to normal Rule 4 forward
    clock.advance(0.20)
    a5 = policy.compute_action(_obs(distance_cm=80.0, detections=[]))
    assert a5.direction == "forward"
    assert a5.speed == 60


def test_rule_2_caution_zone_and_corner_anti_oscillation_hysteresis() -> None:
    clock = _FakeClock()
    policy = RuleBasedYoloPolicy(clock=clock)

    # Center obstacle with p = 200/240 = 0.833 > 0.75, plus slightly heavier left obstacle
    dets_left_heavier = [
        {"class": "Person", "conf": 0.85, "bbox_xyxy": [120, 60, 190, 200]},
        {"class": "Rock/Obstacle", "conf": 0.80, "bbox_xyxy": [10, 100, 80, 150]},
        {"class": "Rock/Obstacle", "conf": 0.80, "bbox_xyxy": [240, 100, 300, 140]},
    ]
    a1 = policy.compute_action(_obs(distance_cm=60.0, detections=dets_left_heavier))
    assert a1.direction == "right"
    assert a1.speed == 50

    # Within hysteresis hold window (0.5 s), slight noise flips right marginally (< 0.20 diff).
    # Policy must hold "right" instead of oscillating to "left".
    clock.advance(0.15)
    dets_right_marginally_heavier = [
        {"class": "Person", "conf": 0.85, "bbox_xyxy": [120, 60, 190, 200]},
        {"class": "Rock/Obstacle", "conf": 0.80, "bbox_xyxy": [10, 100, 80, 140]},
        {"class": "Rock/Obstacle", "conf": 0.80, "bbox_xyxy": [240, 100, 300, 150]},
    ]
    a2 = policy.compute_action(_obs(distance_cm=32.0, detections=dets_right_marginally_heavier))
    assert a2.direction == "right"
    assert a2.speed == 50


def test_rule_3_side_grazing_and_rule_4_clear_corridor_tapering() -> None:
    policy = RuleBasedYoloPolicy()

    # Rule 3: Side grazing left (p = 204/240 = 0.85 > 0.80) -> gentle veer right
    left_graze = [{"class": "Tree/Plant", "conf": 0.80, "bbox_xyxy": [5, 80, 75, 204]}]
    a_left = policy.compute_action(_obs(distance_cm=90.0, detections=left_graze))
    assert a_left.direction == "right"
    assert a_left.speed == 40

    # Rule 3: Side grazing right -> gentle veer left
    right_graze = [{"class": "Tree/Plant", "conf": 0.80, "bbox_xyxy": [240, 80, 315, 210]}]
    a_right = policy.compute_action(_obs(distance_cm=90.0, detections=right_graze))
    assert a_right.direction == "left"
    assert a_right.speed == 40

    # Rule 4: Clear corridor >= 70 cm -> full cruise speed (60)
    a_clear = policy.compute_action(_obs(distance_cm=100.0, detections=[]))
    assert a_clear.direction == "forward"
    assert a_clear.speed == 60

    # Rule 4: Clear corridor in [40, 70) -> linearly tapered down to 40
    a_mid = policy.compute_action(_obs(distance_cm=55.0, detections=[]))
    assert a_mid.direction == "forward"
    assert a_mid.speed == 50

    a_edge = policy.compute_action(_obs(distance_cm=40.0, detections=[]))
    assert a_edge.direction == "forward"
    assert a_edge.speed == 40


def test_dynamic_runtime_settings_update_policy_behavior() -> None:
    state = RoverState()
    policy = RuleBasedYoloPolicy(state=state)

    # Default safe_stop_cm=20.0 -> 25.0 cm is Caution (Rule 2)
    a1 = policy.compute_action(_obs(distance_cm=25.0))
    assert a1.direction in {"left", "right"}

    # Live-tune safe_stop_cm to 30.0 -> 25.0 cm becomes Critical Reflex (Rule 1)
    state.update_runtime_params({"safe_stop_cm": 30.0, "caution_cm": 50.0})
    a2 = policy.compute_action(_obs(distance_cm=25.0))
    assert a2.direction == "backward"
    assert a2.speed == 45


def test_auto_rule_5_minute_virtual_arena_zero_collisions() -> None:
    """Simulate 5 minutes (6,000 ticks @ 20 Hz) in indoor_lab arena with zero collisions."""
    world = build_indoor_lab_arena()
    physics = RoverPhysics(world=world)
    ultrasonic = VirtualUltrasonic(noise_std_cm=0.0)
    firmware = VirtualFirmware(physics=physics, ultrasonic=ultrasonic)
    clock = _FakeClock(start=0.0)
    policy = RuleBasedYoloPolicy(clock=clock)

    dt_nav = 0.05  # 20 Hz navigation loop
    total_ticks = 5 * 60 * 20  # 5 minutes = 6,000 ticks

    for _ in range(total_ticks):
        # Step firmware at 25 ms x 2 = 50 ms per 20 Hz navigation tick.
        telemetry = firmware.tick(dt=0.025)
        telemetry = firmware.tick(dt=0.025)
        dist_cm = float(telemetry["distance_cm"])
        estop = bool(telemetry["emergency_stop"])

        # Project nearby solid obstacles into synthetic 320x240 bounding boxes
        detections: list[dict] = []
        for obj in world.objects:
            if not obj.solid:
                continue
            dx = obj.x - physics.x
            dy = obj.y - physics.y
            rng = math.hypot(dx, dy)
            if rng > 2.5 or rng < 0.05:
                continue
            rel_angle = (math.atan2(dy, dx) - physics.theta + math.pi) % (2 * math.pi) - math.pi
            if abs(rel_angle) > math.radians(32.0):
                continue
            cx = 160.0 - (rel_angle / math.radians(32.0)) * 160.0
            half_w = max(12.0, min(80.0, (obj.width / rng) * 140.0))
            bottom_y = max(40.0, min(238.0, 240.0 - max(0.0, (rng - 0.25) / 2.25) * 160.0))
            detections.append(
                {
                    "class": obj.kind,
                    "conf": 0.9,
                    "bbox_xyxy": [cx - half_w, bottom_y - 60.0, cx + half_w, bottom_y],
                }
            )

        obs = _obs(
            distance_cm=dist_cm,
            detections=detections,
            emergency_stop=estop,
        )
        action = policy.compute_action(obs)
        firmware.apply_cmd(action.direction, action.speed)
        clock.advance(dt_nav)

        # Verify rover never collides with arena walls or solid obstacles
        assert not world.check_collision(
            physics.x, physics.y, physics.params.collision_radius_m  # type: ignore[union-attr]
        ), f"Collision at ({physics.x:.2f}, {physics.y:.2f})"
