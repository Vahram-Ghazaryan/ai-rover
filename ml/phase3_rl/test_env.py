"""Tests and FPS benchmark for ROV-018: RoverGymEnv."""

from __future__ import annotations

import time
import warnings

import numpy as np
from gymnasium.utils.env_checker import check_env

from ml.phase3_rl.rover_env import RoverGymEnv


def test_check_env_discrete_zero_warnings() -> None:
    env = RoverGymEnv(domain_randomization=True, continuous=False)
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            check_env(env, skip_render_check=True)
        env_warnings = [w for w in caught if issubclass(w.category, UserWarning)]
        assert len(env_warnings) == 0, f"Unexpected env_checker warnings: {env_warnings}"
    finally:
        env.close()


def test_check_env_continuous_zero_warnings() -> None:
    env = RoverGymEnv(domain_randomization=True, continuous=True)
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            check_env(env, skip_render_check=True)
        env_warnings = [w for w in caught if issubclass(w.category, UserWarning)]
        assert len(env_warnings) == 0, f"Unexpected env_checker warnings: {env_warnings}"
    finally:
        env.close()


def test_headless_stepping_meets_300_fps() -> None:
    env = RoverGymEnv(domain_randomization=True, continuous=False)
    try:
        env.reset(seed=42)
        n_steps = 300
        t0 = time.perf_counter()
        for _ in range(n_steps):
            _obs, _reward, terminated, truncated, _info = env.step(0)
            if terminated or truncated:
                env.reset()
        elapsed = max(1e-6, time.perf_counter() - t0)
        fps = n_steps / elapsed
        assert fps >= 300.0, f"Expected >= 300 FPS headless, got {fps:.1f} FPS"
    finally:
        env.close()


def test_domain_randomization_and_observation_bounds() -> None:
    env = RoverGymEnv(domain_randomization=True, continuous=False)
    try:
        obs1, info1 = env.reset(seed=1)
        assert obs1["image"].shape == (84, 84, 3)
        assert obs1["image"].dtype == np.uint8
        assert obs1["telemetry"].shape == (6,)
        assert obs1["telemetry"].dtype == np.float32

        obs2, info2 = env.reset(seed=2)
        assert info1["pose"] != info2["pose"] or not np.allclose(
            obs1["telemetry"], obs2["telemetry"]
        )
    finally:
        env.close()
