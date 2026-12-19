"""Evaluation script for Phase 3 Stable-Baselines3 PPO and DQN rover policies."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
from stable_baselines3 import DQN, PPO

from ml.phase3_rl.rover_env import RoverGymEnv


@dataclass(slots=True)
class EvalMetrics:
    algorithm: str
    model_path: str
    episodes: int
    mean_reward: float
    std_reward: float
    success_rate: float
    collision_rate: float
    timeout_rate: float
    mean_steps: float


def load_sb3_model(model_path: str | Path, algorithm: str | None = None, device: str = "cpu") -> tuple[Any, str]:
    """Load an SB3 PPO or DQN checkpoint from disk, inferring algorithm if omitted."""
    path = Path(model_path)
    algo = (algorithm or "").upper().strip()
    if algo in ("RL_PPO", "PPO"):
        return PPO.load(str(path), device=device), "PPO"
    if algo in ("RL_DQN", "DQN"):
        return DQN.load(str(path), device=device), "DQN"

    stem = path.stem.lower()
    if "dqn" in stem:
        return DQN.load(str(path), device=device), "DQN"
    if "ppo" in stem:
        return PPO.load(str(path), device=device), "PPO"

    # Fallback: try PPO first, then DQN
    try:
        return PPO.load(str(path), device=device), "PPO"
    except Exception:  # noqa: BLE001
        return DQN.load(str(path), device=device), "DQN"


def evaluate_policy(
    model: Any,
    algorithm: str = "PPO",
    model_path: str = "",
    episodes: int = 20,
    seed: int = 1000,
    domain_randomization: bool = True,
    continuous: bool = False,
    max_steps: int = 450,
    deterministic: bool = True,
) -> EvalMetrics:
    """Evaluate a trained SB3 model across randomized RoverGymEnv episodes."""
    env = RoverGymEnv(
        domain_randomization=domain_randomization,
        continuous=continuous,
        max_steps=max_steps,
    )
    rewards: list[float] = []
    steps_list: list[int] = []
    successes = 0
    collisions = 0
    timeouts = 0

    try:
        for ep in range(episodes):
            obs, _info = env.reset(seed=seed + ep)
            ep_reward = 0.0
            ep_steps = 0
            terminated = False
            truncated = False
            last_info: dict[str, Any] = {}

            while not (terminated or truncated):
                action, _ = model.predict(obs, deterministic=deterministic)
                obs, reward, terminated, truncated, last_info = env.step(action)
                ep_reward += float(reward)
                ep_steps += 1

            rewards.append(ep_reward)
            steps_list.append(ep_steps)

            goal_dist = float(last_info.get("goal_distance_m", 999.0))
            if terminated and goal_dist < env.goal_tolerance_m:
                successes += 1
            elif terminated:
                collisions += 1
            else:
                timeouts += 1
    finally:
        env.close()

    n = max(1, episodes)
    return EvalMetrics(
        algorithm=algorithm.upper(),
        model_path=str(model_path),
        episodes=episodes,
        mean_reward=round(float(np.mean(rewards)), 3),
        std_reward=round(float(np.std(rewards)), 3),
        success_rate=round(successes / n, 4),
        collision_rate=round(collisions / n, 4),
        timeout_rate=round(timeouts / n, 4),
        mean_steps=round(float(np.mean(steps_list)), 2),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate trained Phase 3 RL rover policy")
    parser.add_argument("--model-path", required=True, help="Path to SB3 .zip checkpoint")
    parser.add_argument("--algo", choices=["ppo", "dqn"], default=None)
    parser.add_argument("--episodes", type=int, default=20)
    parser.add_argument("--seed", type=int, default=1000)
    parser.add_argument("--no-domain-rand", action="store_true")
    parser.add_argument("--continuous", action="store_true")
    parser.add_argument("--max-steps", type=int, default=450)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--save-media", default=None, help="Optional .gif or .mp4 rollout path")
    args = parser.parse_args()

    model, algo = load_sb3_model(args.model_path, algorithm=args.algo, device=args.device)
    metrics = evaluate_policy(
        model=model,
        algorithm=algo,
        model_path=args.model_path,
        episodes=args.episodes,
        seed=args.seed,
        domain_randomization=not args.no_domain_rand,
        continuous=args.continuous,
        max_steps=args.max_steps,
    )
    if args.save_media:
        from ml.phase3_rl.visualize_rl import record_policy_rollout

        media_path = record_policy_rollout(
            model=model,
            output_path=args.save_media,
            episodes=min(2, args.episodes),
            seed=args.seed,
            domain_randomization=not args.no_domain_rand,
            continuous=args.continuous,
            max_steps=args.max_steps,
        )
        print(f"Saved rollout visualization: {media_path}")
    print(json.dumps(asdict(metrics), indent=2))


if __name__ == "__main__":
    main()
