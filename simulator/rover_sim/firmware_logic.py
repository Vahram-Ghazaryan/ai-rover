"""Onboard ESP32-S3 firmware control & safety logic (50 Hz Core 1 emulation)."""

from dataclasses import dataclass, field

from rover_sim.physics import RoverPhysics
from rover_sim.sensors import VirtualUltrasonic


@dataclass
class MotorCommand:
    """Latest command received over WebSocket."""

    mode: str = "cmd"  # "cmd" | "diff_cmd"
    direction: str = "stop"  # "forward" | "backward" | "left" | "right" | "stop"
    speed: int = 0  # 0..100
    left_speed: int = 0  # -100..100
    right_speed: int = 0  # -100..100


@dataclass
class VirtualFirmware:
    """Emulates Core 1 50 Hz safety watchdog, HC-SR04 reflex, and PI wheel sync."""

    physics: RoverPhysics
    ultrasonic: VirtualUltrasonic
    kp: float = 1.2
    ki: float = 0.4
    watchdog_timeout_ms: int = 500
    emergency_stop_cm: float = 15.0
    pi_enabled: bool = True

    sim_time_ms: int = 0
    last_cmd_ms: int = 0
    emergency_stop: bool = False
    watchdog_triggered: bool = False
    current_cmd: MotorCommand = field(default_factory=MotorCommand)
    _pi_integral: float = 0.0
    _last_direction: str = "stop"

    def reset(self) -> None:
        self.sim_time_ms = 0
        self.last_cmd_ms = 0
        self.emergency_stop = False
        self.watchdog_triggered = False
        self.current_cmd = MotorCommand()
        self._pi_integral = 0.0
        self._last_direction = "stop"

    def apply_cmd(self, direction: str, speed: int) -> None:
        """Handle discrete cmd message and refresh watchdog timer."""
        self.current_cmd = MotorCommand(
            mode="cmd",
            direction=direction,
            speed=max(0, min(100, int(speed))),
        )
        self.last_cmd_ms = self.sim_time_ms
        self.watchdog_triggered = False

    def apply_diff_cmd(self, left_speed: int, right_speed: int) -> None:
        """Handle differential diff_cmd message and refresh watchdog timer."""
        self.current_cmd = MotorCommand(
            mode="diff_cmd",
            left_speed=max(-100, min(100, int(left_speed))),
            right_speed=max(-100, min(100, int(right_speed))),
        )
        self.last_cmd_ms = self.sim_time_ms
        self.watchdog_triggered = False

    def handle_ping(self) -> None:
        """Refresh watchdog timer on heartbeat ping."""
        self.last_cmd_ms = self.sim_time_ms
        self.watchdog_triggered = False

    def _speed_pct_to_pwm(self, speed_pct: int) -> float:
        """Map 0..100% speed onto [PWM_MIN=70, PWM_MAX=153] (TRD §5.5)."""
        assert self.physics.params is not None
        if speed_pct <= 0:
            return 0.0
        p = self.physics.params
        pwm = p.pwm_min + (min(speed_pct, 100) / 100.0) * (p.pwm_max - p.pwm_min)
        return min(pwm, float(p.pwm_max))

    def tick(self, dt: float = 0.02) -> dict[str, float | int | bool]:
        """Run one 50 Hz (20 ms) Core 1 control & safety cycle."""
        self.sim_time_ms += int(round(dt * 1000))
        distance_cm = self.ultrasonic.measure(self.physics, self.sim_time_ms / 1000.0)

        # 1. Watchdog check (> 500 ms auto-stop)
        if (self.sim_time_ms - self.last_cmd_ms) > self.watchdog_timeout_ms:
            self.watchdog_triggered = True
            self.current_cmd = MotorCommand(mode="cmd", direction="stop", speed=0)

        # 2. Compute raw requested PWM
        pwm_left, pwm_right, is_forward_intent = self._compute_requested_pwm(dt)

        # 3. HC-SR04 hardware collision reflex (< 15.0 cm overrides forward motion)
        if 1.5 < distance_cm < self.emergency_stop_cm and is_forward_intent:
            self.emergency_stop = True
            pwm_left = 0.0
            pwm_right = 0.0
            self._pi_integral = 0.0
        elif distance_cm >= self.emergency_stop_cm or not is_forward_intent:
            self.emergency_stop = False

        # 4. Step physics & encoders
        self.physics.step(pwm_left, pwm_right, dt=dt)

        return {
            "ts_ms": self.sim_time_ms,
            "distance_cm": round(distance_cm, 2),
            "left_ticks": self.physics.left_ticks,
            "right_ticks": self.physics.right_ticks,
            "left_tps": round(self.physics.left_tps, 2),
            "right_tps": round(self.physics.right_tps, 2),
            "emergency_stop": self.emergency_stop,
        }

    def _compute_requested_pwm(self, dt: float) -> tuple[float, float, bool]:
        assert self.physics.params is not None
        pwm_max = float(self.physics.params.pwm_max)

        if self.current_cmd.mode == "diff_cmd":
            self._pi_integral = 0.0
            self._last_direction = "diff"
            ls = self.current_cmd.left_speed
            rs = self.current_cmd.right_speed
            pwm_l = (
                self._speed_pct_to_pwm(abs(ls)) * (1.0 if ls >= 0 else -1.0)
                if ls != 0
                else 0.0
            )
            pwm_r = (
                self._speed_pct_to_pwm(abs(rs)) * (1.0 if rs >= 0 else -1.0)
                if rs != 0
                else 0.0
            )
            is_forward = (ls + rs) > 0 and (ls > 0 or rs > 0)
            return pwm_l, pwm_r, is_forward

        direction = self.current_cmd.direction
        if direction != self._last_direction:
            self._pi_integral = 0.0
            self._last_direction = direction

        u_base = self._speed_pct_to_pwm(self.current_cmd.speed)
        if direction == "stop" or u_base == 0.0:
            self._pi_integral = 0.0
            return 0.0, 0.0, False

        if direction == "left":
            return -u_base, u_base, False
        if direction == "right":
            return u_base, -u_base, False

        # Straight-line PI sync for forward / backward (TRD §5.5)
        if self.pi_enabled:
            error = self.physics.left_tps - self.physics.right_tps
            self._pi_integral = max(
                -50.0, min(50.0, self._pi_integral + error * dt)
            )
            delta_u = self.kp * error + self.ki * self._pi_integral
        else:
            delta_u = 0.0

        pwm_l_mag = max(0.0, min(pwm_max, u_base - delta_u))
        pwm_r_mag = max(0.0, min(pwm_max, u_base + delta_u))

        if direction == "forward":
            return pwm_l_mag, pwm_r_mag, True
        return -pwm_l_mag, -pwm_r_mag, False
