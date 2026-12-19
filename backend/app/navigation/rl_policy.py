"""Phase 3 RLPolicy: live Stable-Baselines3 (PPO / DQN) inference adapter."""

from __future__ import annotations

import logging
import math
import sys
import threading
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.state import RoverState
from app.navigation.base import BaseNavigationPolicy, ControlAction, Observation
from app.navigation.odometry_mapper import OdometryMapper
from app.navigation.path_planner import PathPlanner
from app.vision.detector import resolve_weights_path

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# Discrete action mapping matching RoverGymEnv (FRD §9 Phase 3)
RL_DISCRETE_ACTION_MAP: dict[int, tuple[str, int]] = {
    0: ("forward", 60),
    1: ("left", 52),
    2: ("right", 52),
    3: ("stop", 0),
}


def _wrap_angle(angle_rad: float) -> float:
    return (angle_rad + math.pi) % (2.0 * math.pi) - math.pi


def build_rl_observation(
    obs: Observation,
    pose: tuple[float, float, float] = (0.0, 0.0, 0.0),
    goal: tuple[float, float] | None = None,
    image_size: int = 84,
    arena_diag_m: float = math.hypot(6.0, 6.0),
) -> dict[str, np.ndarray]:
    """Construct the exact gymnasium.spaces.Dict observation used by RoverGymEnv."""
    if obs.frame_bgr is not None:
        resized = cv2.resize(
            obs.frame_bgr, (image_size, image_size), interpolation=cv2.INTER_LINEAR
        )
        rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB).astype(np.uint8, copy=False)
    else:
        rgb = np.zeros((image_size, image_size, 3), dtype=np.uint8)

    x, y, theta = pose
    if goal is None:
        # Default virtual forward target 3.0 m ahead when operator has not clicked a map goal
        goal_x = x + 3.0 * math.cos(theta)
        goal_y = y + 3.0 * math.sin(theta)
    else:
        goal_x, goal_y = goal

    dx = goal_x - x
    dy = goal_y - y
    goal_dist = math.hypot(dx, dy)
    goal_dist_norm = float(np.clip(goal_dist / max(1e-3, arena_diag_m), 0.0, 1.5))
    goal_angle = _wrap_angle(math.atan2(dy, dx) - theta)

    telemetry = np.array(
        [
            float(np.clip(obs.distance_cm / 400.0, 0.0, 1.0)),
            float(np.clip(obs.left_tps / 60.0, 0.0, 1.5)),
            float(np.clip(obs.right_tps / 60.0, 0.0, 1.5)),
            goal_dist_norm,
            math.sin(goal_angle),
            math.cos(goal_angle),
        ],
        dtype=np.float32,
    )
    return {"image": rgb, "telemetry": telemetry}


class RLPolicy(BaseNavigationPolicy):
    """Live inference adapter for Phase 3 Stable-Baselines3 PPO and DQN checkpoints."""

    def __init__(
        self,
        state: RoverState | None = None,
        mapper: OdometryMapper | None = None,
        planner: PathPlanner | None = None,
        weights_path: str | Path | None = None,
        algorithm: str | None = None,
        device: str = "cpu",
        image_size: int = 84,
        goal_tolerance_m: float = 0.20,
        emergency_stop_cm: float = 15.0,
    ) -> None:
        self._state = state
        self._mapper = mapper
        self._planner = planner
        self._device_name = device
        self._image_size = image_size
        self._goal_tolerance_m = goal_tolerance_m
        self._emergency_stop_cm = emergency_stop_cm

        self._lock = threading.RLock()
        self._model: Any | None = None
        self._algorithm: str | None = None  # "PPO" | "DQN"
        self._is_continuous: bool = False
        self.loaded_weights_path: str | None = None
        self.last_latency_ms: float = 0.0

        if weights_path is not None:
            resolved = resolve_weights_path(str(weights_path))
            if resolved.exists():
                self.reload_weights(resolved, algorithm=algorithm)

    @property
    def is_loaded(self) -> bool:
        with self._lock:
            return self._model is not None

    @property
    def algorithm(self) -> str | None:
        with self._lock:
            return self._algorithm

    def reload_weights(
        self, weights_path: str | Path, algorithm: str | None = None
    ) -> bool:
        """Hot-swap the active SB3 PPO or DQN checkpoint (.zip)."""
        path = Path(weights_path)
        if not path.exists():
            logger.warning("RL weights file not found: %s", path)
            return False

        try:
            from stable_baselines3 import DQN, PPO
        except ImportError:
            logger.error("stable-baselines3 is not installed; cannot load %s", path)
            return False

        # Ensure custom feature extractor class is importable when unpickling checkpoints
        try:
            import ml.phase3_rl.extractors  # noqa: F401
        except Exception:
            pass

        algo_hint = (algorithm or "").upper().strip()
        model: Any | None = None
        resolved_algo: str | None = None

        try:
            if algo_hint in ("RL_PPO", "PPO"):
                model = PPO.load(str(path), device=self._device_name)
                resolved_algo = "PPO"
            elif algo_hint in ("RL_DQN", "DQN"):
                model = DQN.load(str(path), device=self._device_name)
                resolved_algo = "DQN"
            elif "dqn" in path.stem.lower():
                model = DQN.load(str(path), device=self._device_name)
                resolved_algo = "DQN"
            elif "ppo" in path.stem.lower():
                model = PPO.load(str(path), device=self._device_name)
                resolved_algo = "PPO"
            else:
                try:
                    model = PPO.load(str(path), device=self._device_name)
                    resolved_algo = "PPO"
                except Exception:
                    model = DQN.load(str(path), device=self._device_name)
                    resolved_algo = "DQN"
        except Exception as exc:
            logger.exception("Failed to load SB3 RL checkpoint %s: %s", path, exc)
            return False

        is_cont = hasattr(model.action_space, "shape") and len(model.action_space.shape) > 0
        with self._lock:
            self._model = model
            self._algorithm = resolved_algo
            self._is_continuous = is_cont
            self.loaded_weights_path = str(path)

        logger.info("Hot-swapped %s RL model: %s", resolved_algo, path)
        return True

    async def load_active_from_db(
        self, session_factory: async_sessionmaker[AsyncSession]
    ) -> bool:
        """Load the currently active RL_PPO or RL_DQN model registered in PostgreSQL."""
        from app.db.models import AIModel

        try:
            async with session_factory() as db_session:
                stmt = (
                    select(AIModel)
                    .where(AIModel.phase.in_(("RL_PPO", "RL_DQN")), AIModel.is_active.is_(True))
                    .order_by(AIModel.created_at.desc())
                    .limit(1)
                )
                row = (await db_session.execute(stmt)).scalar_one_or_none()
                if row is None:
                    return False
                resolved = resolve_weights_path(row.weights_path)
                if not resolved.exists():
                    return False
                return self.reload_weights(resolved, algorithm=row.phase)
        except Exception as exc:
            logger.warning("Could not load active RL model from DB: %s", exc)
            return False

    def reset(self) -> None:
        return None

    def _current_pose_and_goal(
        self,
    ) -> tuple[tuple[float, float, float], tuple[float, float] | None]:
        if self._mapper is not None:
            p = self._mapper.pose
            pose = (p.x, p.y, p.theta)
        else:
            pose = (0.0, 0.0, 0.0)
        goal = self._planner.goal if self._planner is not None else None
        return pose, goal

    def compute_action(self, obs: Observation) -> ControlAction:
        with self._lock:
            model = self._model
            is_continuous = self._is_continuous

        if model is None:
            return ControlAction(direction="stop", speed=0)

        pose, goal = self._current_pose_and_goal()
        if goal is not None:
            dist_to_goal = math.hypot(goal[0] - pose[0], goal[1] - pose[1])
            if dist_to_goal < self._goal_tolerance_m:
                if self._planner is not None:
                    self._planner.goal_reached = True
                return ControlAction(direction="stop", speed=0)

        t0 = time.perf_counter()
        rl_obs = build_rl_observation(
            obs=obs,
            pose=pose,
            goal=goal,
            image_size=self._image_size,
        )

        try:
            raw_action, _ = model.predict(rl_obs, deterministic=True)
        except Exception as exc:
            logger.exception("RLPolicy inference failed: %s", exc)
            return ControlAction(direction="stop", speed=0)

        self.last_latency_ms = (time.perf_counter() - t0) * 1000.0

        max_cap = 100
        if self._state is not None:
            params = self._state.get_runtime_params()
            if "default_cruise_speed" in params:
                max_cap = max(35, min(100, int(params["default_cruise_speed"])))

        if is_continuous:
            arr = np.asarray(raw_action, dtype=np.float32).reshape(2)
            left_speed = round(float(np.clip(arr[0], -1.0, 1.0)) * min(80, max_cap))
            right_speed = round(float(np.clip(arr[1], -1.0, 1.0)) * min(80, max_cap))
            if (left_speed > 0 or right_speed > 0) and (
                obs.emergency_stop or (0.0 < obs.distance_cm < self._emergency_stop_cm)
            ):
                return ControlAction(direction="stop", speed=0)
            return ControlAction(
                direction="forward" if (left_speed >= 0 and right_speed >= 0) else "stop",
                speed=max(abs(left_speed), abs(right_speed)),
                left_speed=left_speed,
                right_speed=right_speed,
            )

        action_idx = int(np.asarray(raw_action).reshape(-1)[0])
        direction, base_speed = RL_DISCRETE_ACTION_MAP.get(action_idx, ("stop", 0))

        # Enforce HC-SR04 < 15 cm safety reflex underneath
        if direction == "forward" and (
            obs.emergency_stop or (0.0 < obs.distance_cm < self._emergency_stop_cm)
        ):
            return ControlAction(direction="stop", speed=0)

        if direction == "stop":
            return ControlAction(direction="stop", speed=0)

        final_speed = min(max_cap, base_speed)
        return ControlAction(direction=direction, speed=final_speed)
