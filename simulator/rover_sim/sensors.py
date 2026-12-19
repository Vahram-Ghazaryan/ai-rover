"""Virtual HC-SR04 ultrasonic rangefinder with beam cone, noise, and median filter."""

import math
import random
from collections import deque
from dataclasses import dataclass, field

from rover_sim.physics import RoverPhysics


@dataclass
class VirtualUltrasonic:
    """Emulates HC-SR04 at 15 Hz with ±15° beam cone and 3-sample median filter."""

    noise_std_cm: float = 0.3
    min_cm: float = 2.0
    max_cm: float = 400.0
    update_interval_s: float = 1.0 / 15.0
    beam_half_angle_deg: float = 15.0
    _window: deque[float] = field(default_factory=lambda: deque(maxlen=3))
    _last_update_s: float = -1.0
    last_distance_cm: float = 400.0
    rng: random.Random | None = None

    def reset(self) -> None:
        self._window.clear()
        self._last_update_s = -1.0
        self.last_distance_cm = self.max_cm

    def measure(self, physics: RoverPhysics, sim_time_s: float) -> float:
        """Return median-filtered ultrasonic distance in cm (updated at ~15 Hz)."""
        if (
            self._last_update_s >= 0.0
            and (sim_time_s - self._last_update_s) < self.update_interval_s - 1e-6
        ):
            return self.last_distance_cm

        self._last_update_s = sim_time_s
        assert physics.params is not None

        # Sensor mounted at front bumper
        front_offset = physics.params.length_m * 0.5
        ox = physics.x + front_offset * math.cos(physics.theta)
        oy = physics.y + front_offset * math.sin(physics.theta)

        offsets_deg = (-15.0, -7.5, 0.0, 7.5, 15.0)
        min_dist_m = self.max_cm / 100.0
        for deg in offsets_deg:
            angle = physics.theta + math.radians(deg)
            dist_m, _ = physics.world.raycast(
                ox, oy, angle, max_range_m=self.max_cm / 100.0
            )
            if dist_m < min_dist_m:
                min_dist_m = dist_m

        raw_cm = min_dist_m * 100.0
        if self.noise_std_cm > 0.0:
            generator = self.rng if self.rng is not None else random
            raw_cm += generator.gauss(0.0, self.noise_std_cm)
        raw_cm = max(self.min_cm, min(self.max_cm, raw_cm))

        self._window.append(raw_cm)
        sorted_samples = sorted(self._window)
        self.last_distance_cm = sorted_samples[len(sorted_samples) // 2]
        return self.last_distance_cm
