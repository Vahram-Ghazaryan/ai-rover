"""Unit tests for ROV-019: RLPolicy live Stable-Baselines3 (PPO & DQN) adapter."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from ml.phase3_rl.extractors import RoverCNNMLPExtractor
from ml.phase3_rl.rover_env import RoverGymEnv
from stable_baselines3 import DQN, PPO
from stable_baselines3.common.vec_env import DummyVecEnv

from app.navigation.base import Observation
from app.navigation.odometry_mapper import OdometryMapper
from app.navigation.path_planner import PathPlanner
from app.navigation.rl_policy import RLPolicy, build_rl_observation


def _create_tiny_sb3_checkpoint(tmp_path: Path, algo: str) -> Path:
    env = DummyVecEnv([lambda: RoverGymEnv(domain_randomization=False, max_steps=50)])
    policy_kwargs = {
        "features_extractor_class": RoverCNNMLPExtractor,
        "features_extractor_kwargs": {"cnn_dim": 16, "mlp_dim": 32},
        "net_arch": [32, 32],
    }
    try:
        if algo == "PPO":
            model = PPO(
                "MultiInputPolicy",
                env,
                n_steps=16,
                batch_size=8,
                n_epochs=1,
                policy_kwargs=policy_kwargs,
                device="cpu",
                verbose=0,
            )
            path = tmp_path / "rl_ppo_test.zip"
        else:
            model = DQN(
                "MultiInputPolicy",
                env,
                buffer_size=64,
                learning_starts=16,
                batch_size=8,
                policy_kwargs=policy_kwargs,
                device="cpu",
                verbose=0,
            )
            path = tmp_path / "rl_dqn_test.zip"
        model.save(str(path))
        return path
    finally:
        env.close()


def test_unloaded_rl_policy_returns_stop() -> None:
    policy = RLPolicy()
    assert not policy.is_loaded
    obs = Observation(
        frame_bgr=np.zeros((240, 320, 3), dtype=np.uint8),
        distance_cm=150.0,
        left_tps=15.0,
        right_tps=15.0,
    )
    action = policy.compute_action(obs)
    assert action.direction == "stop"
    assert action.speed == 0


def test_build_rl_observation_matches_rover_env_space() -> None:
    obs = Observation(
        frame_bgr=np.full((240, 320, 3), 100, dtype=np.uint8),
        distance_cm=200.0,
        left_tps=30.0,
        right_tps=30.0,
    )
    rl_obs = build_rl_observation(obs, pose=(1.0, 1.0, 0.0), goal=(4.0, 1.0))
    assert rl_obs["image"].shape == (84, 84, 3)
    assert rl_obs["image"].dtype == np.uint8
    assert rl_obs["telemetry"].shape == (6,)
    assert rl_obs["telemetry"].dtype == np.float32
    assert np.isclose(rl_obs["telemetry"][0], 0.5)
    assert np.isclose(rl_obs["telemetry"][4], 0.0, atol=1e-5)  # sin(0)
    assert np.isclose(rl_obs["telemetry"][5], 1.0, atol=1e-5)  # cos(0)


def test_rl_policy_loads_and_hot_swaps_ppo_and_dqn(tmp_path: Path) -> None:
    ppo_zip = _create_tiny_sb3_checkpoint(tmp_path, "PPO")
    dqn_zip = _create_tiny_sb3_checkpoint(tmp_path, "DQN")

    mapper = OdometryMapper()
    planner = PathPlanner(mapper)
    planner.set_goal(3.0, 0.5)

    policy = RLPolicy(mapper=mapper, planner=planner, weights_path=ppo_zip, algorithm="RL_PPO")
    assert policy.is_loaded
    assert policy.algorithm == "PPO"

    obs = Observation(
        frame_bgr=np.full((240, 320, 3), 80, dtype=np.uint8),
        distance_cm=120.0,
        left_tps=20.0,
        right_tps=20.0,
    )
    act_ppo = policy.compute_action(obs)
    assert act_ppo.direction in {"forward", "left", "right", "stop"}
    assert 0 <= act_ppo.speed <= 100
    assert policy.last_latency_ms >= 0.0

    assert policy.reload_weights(dqn_zip, algorithm="RL_DQN")
    assert policy.algorithm == "DQN"
    act_dqn = policy.compute_action(obs)
    assert act_dqn.direction in {"forward", "left", "right", "stop"}


def test_rl_policy_stops_at_goal_and_respects_safety_reflex(tmp_path: Path) -> None:
    ppo_zip = _create_tiny_sb3_checkpoint(tmp_path, "PPO")
    mapper = OdometryMapper()
    planner = PathPlanner(mapper)
    planner.set_goal(0.05, 0.05)  # Within 0.20 m goal tolerance of origin (0, 0)

    policy = RLPolicy(mapper=mapper, planner=planner, weights_path=ppo_zip, algorithm="RL_PPO")
    obs = Observation(
        frame_bgr=np.zeros((240, 320, 3), dtype=np.uint8),
        distance_cm=150.0,
    )
    action = policy.compute_action(obs)
    assert action.direction == "stop"
    assert action.speed == 0
    assert planner.goal_reached is True

    # Reset goal far away and verify ultrasonic safety reflex blocks forward motion
    planner.set_goal(4.0, 0.0)

    class _AlwaysForwardModel:
        action_space = type("S", (), {"shape": ()})()

        def predict(
            self, _obs: dict[str, np.ndarray], deterministic: bool = True
        ) -> tuple[int, None]:
            return 0, None

    policy._model = _AlwaysForwardModel()
    policy._is_continuous = False
    danger_obs = Observation(
        frame_bgr=np.zeros((240, 320, 3), dtype=np.uint8),
        distance_cm=10.0,
        emergency_stop=False,
    )
    safe_action = policy.compute_action(danger_obs)
    assert safe_action.direction == "stop"
    assert safe_action.speed == 0
