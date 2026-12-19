"""Headless Gymnasium RL environment (RoverGymEnv) with Sim2Real domain randomization."""

from __future__ import annotations

import math
import random
from collections import deque
from typing import Any, ClassVar

import cv2
import gymnasium as gym
import numpy as np
from gymnasium import spaces
from rover_sim.firmware_logic import VirtualFirmware
from rover_sim.physics import RoverChassisParams, RoverPhysics
from rover_sim.renderer import CameraRenderer
from rover_sim.sensors import VirtualUltrasonic
from rover_sim.world import ArenaWorld, SceneObject

_ACTION_MAP: dict[int, tuple[str, int]] = {
    0: ("forward", 60),
    1: ("left", 52),
    2: ("right", 52),
    3: ("stop", 0),
}


def _wrap_angle(angle_rad: float) -> float:
    return (angle_rad + math.pi) % (2.0 * math.pi) - math.pi


class RoverGymEnv(gym.Env[dict[str, np.ndarray], Any]):
    """Fast-stepping Gymnasium environment wrapping the virtual 4WD rover simulator."""

    metadata: ClassVar[dict[str, Any]] = {"render_modes": ["rgb_array"], "render_fps": 20}

    def __init__(
        self,
        image_size: int = 84,
        arena_size_m: float = 6.0,
        max_steps: int = 300,
        physics_substeps: int = 2,
        dt: float = 0.025,
        continuous: bool = False,
        domain_randomization: bool = True,
        goal_tolerance_m: float = 0.20,
        collision_cm: float = 12.0,
        progress_shaping_scale: float = 10.0,
        render_mode: str | None = None,
    ) -> None:
        super().__init__()
        self.image_size = image_size
        self.arena_size_m = arena_size_m
        self.max_steps = max_steps
        self.physics_substeps = max(1, physics_substeps)
        self.dt = dt
        self.continuous = continuous
        self.domain_randomization = domain_randomization
        self.goal_tolerance_m = goal_tolerance_m
        self.collision_cm = collision_cm
        self.progress_shaping_scale = progress_shaping_scale
        self.render_mode = render_mode

        self.observation_space = spaces.Dict(
            {
                "image": spaces.Box(
                    low=0,
                    high=255,
                    shape=(image_size, image_size, 3),
                    dtype=np.uint8,
                ),
                "telemetry": spaces.Box(
                    low=np.array([0.0, 0.0, 0.0, 0.0, -1.0, -1.0], dtype=np.float32),
                    high=np.array([1.0, 1.5, 1.5, 1.5, 1.0, 1.0], dtype=np.float32),
                    dtype=np.float32,
                ),
            }
        )

        if continuous:
            self.action_space = spaces.Box(
                low=-1.0, high=1.0, shape=(2,), dtype=np.float32
            )
        else:
            # 0: Forward, 1: Left, 2: Right, 3: Stop (FRD §9 Phase 3)
            self.action_space = spaces.Discrete(4)

        self._world: ArenaWorld | None = None
        self._physics: RoverPhysics | None = None
        self._ultrasonic: VirtualUltrasonic | None = None
        self._firmware: VirtualFirmware | None = None
        self._renderer = CameraRenderer(
            width=image_size,
            height=image_size,
            mars_theme=False,
        )

        self._goal_x: float = 4.5
        self._goal_y: float = 3.0
        self._prev_goal_dist: float = 0.0
        self._step_count: int = 0
        self._cam_alpha: float = 1.0
        self._cam_beta: float = 0.0
        self._action_latency: int = 0
        self._action_queue: deque[Any] = deque()
        self._last_telem: dict[str, Any] = {
            "distance_cm": 200.0,
            "left_tps": 0.0,
            "right_tps": 0.0,
            "emergency_stop": False,
        }

    def _build_episode_world(self) -> tuple[ArenaWorld, float, float, bool]:
        rng = self.np_random
        size = self.arena_size_m
        spawn_x = float(rng.uniform(0.8, 1.6))
        spawn_y = float(rng.uniform(1.0, size - 1.0))
        spawn_theta = float(rng.uniform(-math.pi / 4.0, math.pi / 4.0))

        goal_x = float(rng.uniform(size - 1.8, size - 0.8))
        goal_y = float(rng.uniform(1.0, size - 1.0))
        mars_theme = bool(rng.integers(0, 2)) if self.domain_randomization else False

        world = ArenaWorld(
            width_m=size,
            height_m=size,
            spawn_x=spawn_x,
            spawn_y=spawn_y,
            spawn_theta=spawn_theta,
        )

        n_obstacles = int(rng.integers(3, 6)) if self.domain_randomization else 3
        kinds = ["rock", "box"] if mars_theme else ["box", "chair", "potted_plant"]
        colors = {
            "rock": (70, 90, 140),
            "box": (85, 135, 185),
            "chair": (60, 110, 165),
            "potted_plant": (50, 150, 50),
        }

        for _ in range(n_obstacles):
            ox = float(rng.uniform(1.2, size - 1.2))
            oy = float(rng.uniform(0.9, size - 0.9))
            if math.hypot(ox - spawn_x, oy - spawn_y) < 0.85:
                continue
            if math.hypot(ox - goal_x, oy - goal_y) < 0.85:
                continue
            kind = kinds[int(rng.integers(0, len(kinds)))]
            dim = float(rng.uniform(0.30, 0.55))
            world.objects.append(
                SceneObject(
                    kind=kind,
                    x=ox,
                    y=oy,
                    width=dim,
                    depth=dim,
                    height=float(rng.uniform(0.45, 0.95)),
                    color_bgr=colors[kind],
                )
            )

        world.objects.append(
            SceneObject(
                kind="beacon",
                x=goal_x,
                y=goal_y,
                width=0.25,
                depth=0.25,
                height=1.10,
                color_bgr=(40, 220, 40),
                solid=False,
            )
        )
        return world, goal_x, goal_y, mars_theme

    def _get_obs(self) -> dict[str, np.ndarray]:
        assert self._physics is not None and self._world is not None
        bgr = self._renderer.render_bgr(self._physics, self._world)
        if self.domain_randomization:
            bgr = cv2.convertScaleAbs(bgr, alpha=self._cam_alpha, beta=self._cam_beta)
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)

        dx = self._goal_x - self._physics.x
        dy = self._goal_y - self._physics.y
        goal_dist = math.hypot(dx, dy)
        max_diag = math.hypot(self.arena_size_m, self.arena_size_m)
        goal_dist_norm = float(np.clip(goal_dist / max_diag, 0.0, 1.5))
        goal_angle = _wrap_angle(math.atan2(dy, dx) - self._physics.theta)

        telem = np.array(
            [
                np.clip(float(self._last_telem["distance_cm"]) / 400.0, 0.0, 1.0),
                np.clip(float(self._last_telem["left_tps"]) / 60.0, 0.0, 1.5),
                np.clip(float(self._last_telem["right_tps"]) / 60.0, 0.0, 1.5),
                goal_dist_norm,
                math.sin(goal_angle),
                math.cos(goal_angle),
            ],
            dtype=np.float32,
        )
        return {"image": rgb.astype(np.uint8, copy=False), "telemetry": telem}

    def _get_info(self) -> dict[str, Any]:
        assert self._physics is not None
        dist = math.hypot(self._goal_x - self._physics.x, self._goal_y - self._physics.y)
        return {
            "goal_distance_m": round(dist, 4),
            "distance_cm": round(float(self._last_telem["distance_cm"]), 2),
            "pose": (round(self._physics.x, 3), round(self._physics.y, 3), round(self._physics.theta, 3)),
            "step_count": self._step_count,
        }

    def reset(
        self, *, seed: int | None = None, options: dict[str, Any] | None = None
    ) -> tuple[dict[str, np.ndarray], dict[str, Any]]:
        super().reset(seed=seed)
        world, goal_x, goal_y, mars_theme = self._build_episode_world()
        self._world = world
        self._goal_x = goal_x
        self._goal_y = goal_y
        self._renderer.mars_theme = mars_theme

        rng = self.np_random
        if self.domain_randomization:
            left_gain = float(rng.uniform(0.92, 1.08))
            right_gain = float(rng.uniform(0.92, 1.08))
            turn_eff = float(rng.uniform(0.20, 0.30))
            noise_std = float(rng.uniform(0.0, 2.0))
            self._cam_alpha = float(rng.uniform(0.80, 1.20))
            self._cam_beta = float(rng.uniform(-20.0, 20.0))
            self._action_latency = int(rng.integers(1, 3))  # 1-2 step latency
        else:
            left_gain = 1.0
            right_gain = 0.98
            turn_eff = 0.25
            noise_std = 0.0
            self._cam_alpha = 1.0
            self._cam_beta = 0.0
            self._action_latency = 0

        params = RoverChassisParams(
            left_motor_gain=left_gain,
            right_motor_gain=right_gain,
            skid_steer_turn_efficiency=turn_eff,
        )
        self._physics = RoverPhysics(world=world, params=params)
        sensor_rng = random.Random(int(rng.integers(0, 2**31 - 1)))
        self._ultrasonic = VirtualUltrasonic(noise_std_cm=noise_std, rng=sensor_rng)
        self._firmware = VirtualFirmware(
            physics=self._physics,
            ultrasonic=self._ultrasonic,
            watchdog_timeout_ms=5000,
        )
        self._step_count = 0
        self._action_queue.clear()
        default_act = np.zeros(2, dtype=np.float32) if self.continuous else 3
        for _ in range(self._action_latency):
            self._action_queue.append(default_act)

        self._last_telem = self._firmware.tick(dt=self.dt)
        self._prev_goal_dist = math.hypot(
            self._goal_x - self._physics.x, self._goal_y - self._physics.y
        )
        return self._get_obs(), self._get_info()

    def _apply_action(self, action: Any) -> tuple[bool, bool]:
        """Dispatch discrete or continuous action; return (is_moving_cmd, is_forward_intent)."""
        assert self._firmware is not None
        if self.continuous:
            arr = np.asarray(action, dtype=np.float32).reshape(2)
            left_pct = round(float(np.clip(arr[0], -1.0, 1.0)) * 80.0)
            right_pct = round(float(np.clip(arr[1], -1.0, 1.0)) * 80.0)
            self._firmware.apply_diff_cmd(left_pct, right_pct)
            return (abs(left_pct) > 10 or abs(right_pct) > 10), (left_pct > 0 and right_pct > 0)

        act_idx = int(action)
        direction, speed = _ACTION_MAP.get(act_idx, ("stop", 0))
        self._firmware.apply_cmd(direction, speed)
        return (direction != "stop"), (direction == "forward")

    def step(
        self, action: Any
    ) -> tuple[dict[str, np.ndarray], float, bool, bool, dict[str, Any]]:
        assert self._physics is not None and self._firmware is not None
        self._step_count += 1

        # Apply Sim2Real 1-2 step action latency buffer
        if self._action_latency > 0:
            self._action_queue.append(action)
            delayed_action = self._action_queue.popleft()
        else:
            delayed_action = action

        is_moving, _is_fwd = self._apply_action(delayed_action)
        for _ in range(self.physics_substeps):
            self._last_telem = self._firmware.tick(dt=self.dt)

        curr_dist = math.hypot(
            self._goal_x - self._physics.x, self._goal_y - self._physics.y
        )
        progress = self._prev_goal_dist - curr_dist
        self._prev_goal_dist = curr_dist

        # Time/energy step penalty + dense potential-based progress shaping
        reward = -1.0 + self.progress_shaping_scale * progress
        terminated = False
        truncated = False

        distance_cm = float(self._last_telem["distance_cm"])
        stalled = (
            is_moving
            and float(self._last_telem["left_tps"]) == 0.0
            and float(self._last_telem["right_tps"]) == 0.0
            and self._step_count > 3
        )

        if curr_dist < self.goal_tolerance_m:
            reward += 100.0
            terminated = True
        elif (0.0 < distance_cm < self.collision_cm) or stalled:
            reward -= 50.0
            terminated = True
        elif self._step_count >= self.max_steps:
            truncated = True

        return self._get_obs(), float(reward), terminated, truncated, self._get_info()

    def render(self) -> np.ndarray | None:
        if self.render_mode == "rgb_array" and self._physics is not None and self._world is not None:
            bgr = self._renderer.render_bgr(self._physics, self._world)
            return cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        return None

    def close(self) -> None:
        self._renderer.close()
