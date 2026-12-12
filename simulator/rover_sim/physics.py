"""4WD skid-steer differential kinematics and LM393 wheel encoder model."""

import math
from dataclasses import dataclass

from rover_sim.world import ArenaWorld


@dataclass(slots=True)
class RoverChassisParams:
    """Physical and electrical constants matching TRD §4-5 and rover_design.md."""

    length_m: float = 0.255
    width_m: float = 0.155
    wheel_diameter_m: float = 0.065
    slots_per_rev: int = 20
    pwm_min: int = 70
    pwm_max: int = 153  # 60% duty cap (153 / 255)
    max_wheel_speed_mps: float = 0.65
    left_motor_gain: float = 1.0
    right_motor_gain: float = 0.95  # 5% default asymmetry to exercise PI sync
    skid_steer_turn_efficiency: float = 0.25  # 4WD lateral tire scrub factor
    collision_radius_m: float = 0.13

    @property
    def wheel_circumference_m(self) -> float:
        return math.pi * self.wheel_diameter_m

    @property
    def meters_per_tick(self) -> float:
        return self.wheel_circumference_m / self.slots_per_rev


@dataclass
class RoverPhysics:
    """Deterministic 50 Hz 4WD skid-steer kinematics and encoder simulator."""

    world: ArenaWorld
    params: RoverChassisParams | None = None
    x: float = 0.0
    y: float = 0.0
    theta: float = 0.0
    left_ticks: int = 0
    right_ticks: int = 0
    left_tps: float = 0.0
    right_tps: float = 0.0
    _v_left_mps: float = 0.0
    _v_right_mps: float = 0.0
    _left_dist_accum_m: float = 0.0
    _right_dist_accum_m: float = 0.0

    def __post_init__(self) -> None:
        if self.params is None:
            self.params = RoverChassisParams()
        if self.x == 0.0 and self.y == 0.0:
            self.x = self.world.spawn_x
            self.y = self.world.spawn_y
            self.theta = self.world.spawn_theta

    def reset(
        self, x: float | None = None, y: float | None = None, theta: float | None = None
    ) -> None:
        """Reset rover pose and encoder counters."""
        self.x = self.world.spawn_x if x is None else x
        self.y = self.world.spawn_y if y is None else y
        self.theta = self.world.spawn_theta if theta is None else theta
        self.left_ticks = 0
        self.right_ticks = 0
        self.left_tps = 0.0
        self.right_tps = 0.0
        self._v_left_mps = 0.0
        self._v_right_mps = 0.0
        self._left_dist_accum_m = 0.0
        self._right_dist_accum_m = 0.0

    def _pwm_to_speed_mps(self, pwm: float, motor_gain: float) -> float:
        """Map signed PWM (-153..153) with deadband to linear wheel speed (m/s)."""
        assert self.params is not None
        abs_pwm = abs(pwm)
        if abs_pwm < self.params.pwm_min:
            return 0.0
        clamped = min(abs_pwm, float(self.params.pwm_max))
        ratio = (clamped - self.params.pwm_min) / (
            self.params.pwm_max - self.params.pwm_min
        )
        # Keep non-zero minimum motion right at pwm_min
        speed = (0.15 + 0.85 * ratio) * self.params.max_wheel_speed_mps * motor_gain
        return math.copysign(speed, pwm)

    def step(self, pwm_left: float, pwm_right: float, dt: float = 0.02) -> None:
        """Advance chassis pose and wheel encoders by dt seconds."""
        assert self.params is not None
        target_v_left = self._pwm_to_speed_mps(pwm_left, self.params.left_motor_gain)
        target_v_right = self._pwm_to_speed_mps(pwm_right, self.params.right_motor_gain)

        # Active brake (pwm == 0) halts immediately; otherwise apply 80 ms motor inertia lag
        if pwm_left == 0.0 and pwm_right == 0.0:
            self._v_left_mps = 0.0
            self._v_right_mps = 0.0
        else:
            alpha = dt / (0.08 + dt)
            self._v_left_mps += alpha * (target_v_left - self._v_left_mps)
            self._v_right_mps += alpha * (target_v_right - self._v_right_mps)

        v_left = self._v_left_mps
        v_right = self._v_right_mps

        v_linear = 0.5 * (v_left + v_right)
        omega = (
            (v_right - v_left) / self.params.width_m
        ) * self.params.skid_steer_turn_efficiency

        next_theta = (self.theta + omega * dt) % (2.0 * math.pi)
        next_x = self.x + v_linear * math.cos(next_theta) * dt
        next_y = self.y + v_linear * math.sin(next_theta) * dt

        if self.world.check_collision(next_x, next_y, self.params.collision_radius_m):
            # Wall/obstacle stall: wheels cannot advance, encoders report 0 TPS
            self.left_tps = 0.0
            self.right_tps = 0.0
            return

        self.theta = next_theta
        self.x = next_x
        self.y = next_y

        dl = abs(v_left) * dt
        dr = abs(v_right) * dt
        self._left_dist_accum_m += dl
        self._right_dist_accum_m += dr

        mpt = self.params.meters_per_tick
        new_left_ticks = int(self._left_dist_accum_m // mpt)
        new_right_ticks = int(self._right_dist_accum_m // mpt)

        if new_left_ticks > 0:
            self.left_ticks += new_left_ticks
            self._left_dist_accum_m -= new_left_ticks * mpt
        if new_right_ticks > 0:
            self.right_ticks += new_right_ticks
            self._right_dist_accum_m -= new_right_ticks * mpt

        self.left_tps = abs(v_left) / mpt
        self.right_tps = abs(v_right) / mpt
