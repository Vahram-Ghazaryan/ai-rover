"""Phase 3 Reinforcement Learning training pipeline (Stable-Baselines3 PPO & DQN)."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import gymnasium as gym
from stable_baselines3 import DQN, PPO
from stable_baselines3.common.callbacks import BaseCallback, CallbackList, EvalCallback
from stable_baselines3.common.monitor import Monitor
from stable_baselines3.common.vec_env import (
    DummyVecEnv,
    SubprocVecEnv,
    VecEnv,
    VecTransposeImage,
)

from ml.phase3_rl.eval_rl import EvalMetrics, evaluate_policy
from ml.phase3_rl.extractors import RoverCNNMLPExtractor
from ml.phase3_rl.rover_env import RoverGymEnv

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"


class _TrainingShapingWrapper(gym.Wrapper):
    """Adds heading-alignment and obstacle-clearance shaping during training only."""

    def __init__(self, env: gym.Env) -> None:
        super().__init__(env)
        self._prev_cos: float = 0.0
        self._prev_dist_norm: float = 1.0

    def reset(self, **kwargs: Any) -> tuple[Any, dict[str, Any]]:
        obs, info = self.env.reset(**kwargs)
        self._prev_cos = float(obs["telemetry"][5])
        self._prev_dist_norm = float(obs["telemetry"][0])
        return obs, info

    def step(self, action: Any) -> tuple[Any, float, bool, bool, dict[str, Any]]:
        obs, reward, terminated, truncated, info = self.env.step(action)
        cos_angle = float(obs["telemetry"][5])
        dist_norm = float(obs["telemetry"][0])
        heading_delta = cos_angle - self._prev_cos
        self._prev_cos = cos_angle

        shaping = 0.35 * cos_angle + 1.5 * heading_delta
        act_idx = int(action) if not isinstance(action, (list, tuple)) and getattr(action, "ndim", 0) == 0 else -1

        if self._prev_dist_norm < 0.16 and act_idx == 0:  # < 64 cm obstacle ahead
            shaping -= 2.0
        if act_idx == 3:  # Discourage idle stop during training
            shaping -= 0.3
        if dist_norm < 0.10:  # < 40 cm close proximity warning
            shaping -= 1.0

        self._prev_dist_norm = dist_norm
        return obs, float(reward) + shaping, terminated, truncated, info


@dataclass(slots=True)
class RLTrainResult:
    algorithm: str
    checkpoint_path: Path
    tensorboard_dir: Path
    eval_metrics: EvalMetrics


def _make_env_fn(
    seed: int,
    rank: int,
    domain_randomization: bool,
    continuous: bool,
    max_steps: int,
    training_shaping: bool = False,
) -> Any:
    def _init() -> Monitor:
        env: gym.Env = RoverGymEnv(
            domain_randomization=domain_randomization,
            continuous=continuous,
            max_steps=max_steps,
            progress_shaping_scale=55.0 if training_shaping else 10.0,
        )
        if training_shaping:
            env = _TrainingShapingWrapper(env)
        env.reset(seed=seed + rank)
        return Monitor(env)

    return _init


class _RolloutVisualizerCallback(BaseCallback):
    """Periodically saves a 2D map + camera rollout GIF during RL training."""

    def __init__(
        self,
        output_dir: Path,
        every_steps: int,
        domain_randomization: bool,
        continuous: bool,
        max_steps: int,
        seed: int,
    ) -> None:
        super().__init__(verbose=0)
        self.output_dir = output_dir
        self.every_steps = max(1, every_steps)
        self.domain_randomization = domain_randomization
        self.continuous = continuous
        self.max_steps = max_steps
        self.seed = seed
        self._last_saved_step = 0

    def _on_step(self) -> bool:
        if (self.num_timesteps - self._last_saved_step) >= self.every_steps:
            from ml.phase3_rl.visualize_rl import record_policy_rollout

            self._last_saved_step = self.num_timesteps
            out_path = self.output_dir / f"step_{self.num_timesteps:07d}.gif"
            record_policy_rollout(
                model=self.model,
                output_path=out_path,
                episodes=1,
                seed=self.seed,
                domain_randomization=self.domain_randomization,
                continuous=self.continuous,
                max_steps=min(250, self.max_steps),
                frame_stride=2,
            )
        return True


def build_vec_env(
    n_envs: int,
    seed: int,
    domain_randomization: bool = True,
    continuous: bool = False,
    max_steps: int = 300,
    use_subproc: bool = True,
    training_shaping: bool = False,
) -> VecEnv:
    """Create a SubprocVecEnv (when n_envs > 1) or DummyVecEnv of RoverGymEnv instances."""
    env_fns = [
        _make_env_fn(
            seed=seed,
            rank=i,
            domain_randomization=domain_randomization,
            continuous=continuous,
            max_steps=max_steps,
            training_shaping=training_shaping,
        )
        for i in range(max(1, n_envs))
    ]
    vec: VecEnv = (
        SubprocVecEnv(env_fns, start_method="spawn")
        if (use_subproc and n_envs > 1)
        else DummyVecEnv(env_fns)
    )
    return VecTransposeImage(vec)


async def _register_model_in_db(
    name: str,
    phase: str,
    version: str,
    weights_path: str,
    metrics: dict[str, Any],
) -> None:
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))
    from app.db.engine import async_session_factory
    from app.db.repositories import create_db_model

    await create_db_model(
        async_session_factory,
        name=name,
        phase=phase,
        version=version,
        weights_path=weights_path,
        metrics=metrics,
    )


def train_rl_agent(
    algorithm: str = "ppo",
    total_timesteps: int = 60_000,
    n_envs: int = 4,
    output_dir: str | Path = "ml/weights",
    tensorboard_log: str | Path = "ml/logs/phase3_rl",
    model_name: str | None = None,
    version: str = "v1",
    seed: int = 42,
    domain_randomization: bool = True,
    continuous: bool = False,
    max_steps: int = 450,
    eval_freq: int = 10_000,
    n_eval_episodes: int = 20,
    device: str = "cpu",
    use_subproc: bool = True,
    register_db: bool = False,
    resume_from: str | Path | None = None,
    visualize_dir: str | Path | None = None,
) -> RLTrainResult:
    """Train a PPO or DQN rover navigation agent with EvalCallback and TensorBoard logging."""
    algo = algorithm.lower().strip()
    if algo not in ("ppo", "dqn"):
        raise ValueError(f"Unsupported RL algorithm '{algorithm}'. Choose 'ppo' or 'dqn'.")
    if algo == "dqn" and continuous:
        raise ValueError("DQN requires discrete action space (continuous=False).")

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    tb_dir = Path(tensorboard_log)
    tb_dir.mkdir(parents=True, exist_ok=True)

    run_name = model_name or f"rl_{algo}_{version}"
    best_model_dir = out_dir / f".best_{run_name}"
    best_model_dir.mkdir(parents=True, exist_ok=True)
    final_zip_path = out_dir / f"{run_name}.zip"

    effective_n_envs = max(1, n_envs) if algo == "ppo" else max(1, min(n_envs, 4))
    train_env = build_vec_env(
        n_envs=effective_n_envs,
        seed=seed,
        domain_randomization=domain_randomization,
        continuous=continuous,
        max_steps=max_steps,
        use_subproc=use_subproc and effective_n_envs > 1,
        training_shaping=True,
    )
    eval_env = build_vec_env(
        n_envs=1,
        seed=seed + 10_000,
        domain_randomization=domain_randomization,
        continuous=continuous,
        max_steps=max_steps,
        use_subproc=False,
        training_shaping=False,
    )

    policy_kwargs: dict[str, Any] = {
        "features_extractor_class": RoverCNNMLPExtractor,
        "features_extractor_kwargs": {"cnn_dim": 16, "mlp_dim": 64},
        "net_arch": [128, 64],
    }

    eval_callback = EvalCallback(
        eval_env,
        best_model_save_path=str(best_model_dir),
        log_path=str(tb_dir / f"{run_name}_eval"),
        eval_freq=max(500, eval_freq // effective_n_envs),
        n_eval_episodes=min(10, max(5, n_eval_episodes // 2)),
        deterministic=True,
        render=False,
        verbose=1,
    )

    callbacks: list[BaseCallback] = [eval_callback]
    if visualize_dir is not None:
        callbacks.append(
            _RolloutVisualizerCallback(
                output_dir=Path(visualize_dir),
                every_steps=eval_freq,
                domain_randomization=domain_randomization,
                continuous=continuous,
                max_steps=max_steps,
                seed=seed + 20_000,
            )
        )

    try:
        if resume_from is not None and Path(resume_from).exists():
            if algo == "ppo":
                model = PPO.load(str(resume_from), env=train_env, device=device)
            else:
                model = DQN.load(str(resume_from), env=train_env, device=device)
                model.exploration_initial_eps = 0.20
                model.exploration_final_eps = 0.02
                model.exploration_fraction = 0.4
            model.tensorboard_log = str(tb_dir)
        elif algo == "ppo":
            model: Any = PPO(
                policy="MultiInputPolicy",
                env=train_env,
                learning_rate=3e-4,
                n_steps=max(256, 2048 // effective_n_envs),
                batch_size=64,
                n_epochs=10,
                gamma=0.99,
                gae_lambda=0.95,
                clip_range=0.2,
                ent_coef=0.015,
                policy_kwargs=policy_kwargs,
                tensorboard_log=str(tb_dir),
                seed=seed,
                device=device,
                verbose=1,
            )
        else:
            model = DQN(
                policy="MultiInputPolicy",
                env=train_env,
                learning_rate=3e-4,
                buffer_size=min(35_000, max(10_000, total_timesteps)),
                learning_starts=min(1_000, max(256, total_timesteps // 25)),
                batch_size=64,
                gamma=0.99,
                train_freq=8,
                gradient_steps=2,
                target_update_interval=1_000,
                exploration_fraction=0.25,
                exploration_initial_eps=1.0,
                exploration_final_eps=0.05,
                policy_kwargs=policy_kwargs,
                tensorboard_log=str(tb_dir),
                seed=seed,
                device=device,
                verbose=1,
            )

        model.learn(
            total_timesteps=total_timesteps,
            callback=CallbackList(callbacks),
            tb_log_name=run_name,
            progress_bar=False,
        )

        best_candidate = best_model_dir / "best_model.zip"
        if best_candidate.exists():
            shutil.copy2(best_candidate, final_zip_path)
            best_model = (
                PPO.load(str(final_zip_path), device=device)
                if algo == "ppo"
                else DQN.load(str(final_zip_path), device=device)
            )
        else:
            model.save(str(final_zip_path))
            best_model = model
    finally:
        train_env.close()
        eval_env.close()
        shutil.rmtree(best_model_dir, ignore_errors=True)

    eval_metrics = evaluate_policy(
        model=best_model,
        algorithm=algo.upper(),
        model_path=str(final_zip_path),
        episodes=n_eval_episodes,
        seed=seed + 50_000,
        domain_randomization=domain_randomization,
        continuous=continuous,
        max_steps=max_steps,
        deterministic=True,
    )

    if register_db:
        phase = "RL_PPO" if algo == "ppo" else "RL_DQN"
        try:
            rel_path = str(final_zip_path.resolve().relative_to(REPO_ROOT))
        except ValueError:
            rel_path = str(final_zip_path)
        with contextlib.suppress(Exception):
            asyncio.run(
                _register_model_in_db(
                    name=run_name,
                    phase=phase,
                    version=version,
                    weights_path=rel_path,
                    metrics={
                        "mean_reward": eval_metrics.mean_reward,
                        "success_rate": eval_metrics.success_rate,
                        "collision_rate": eval_metrics.collision_rate,
                        "mean_steps": eval_metrics.mean_steps,
                    },
                )
            )

    return RLTrainResult(
        algorithm=algo.upper(),
        checkpoint_path=final_zip_path,
        tensorboard_dir=tb_dir,
        eval_metrics=eval_metrics,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Train Phase 3 RL Rover Navigation (PPO / DQN)")
    parser.add_argument("--algo", choices=["ppo", "dqn"], default="ppo")
    parser.add_argument("--timesteps", type=int, default=60_000)
    parser.add_argument("--n-envs", type=int, default=4)
    parser.add_argument("--output-dir", default="ml/weights")
    parser.add_argument("--tensorboard-log", default="ml/logs/phase3_rl")
    parser.add_argument("--model-name", default=None)
    parser.add_argument("--version", default="v1")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--no-domain-rand", action="store_true")
    parser.add_argument("--continuous", action="store_true")
    parser.add_argument("--max-steps", type=int, default=450)
    parser.add_argument("--eval-freq", type=int, default=10_000)
    parser.add_argument("--eval-episodes", type=int, default=20)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--no-subproc", action="store_true")
    parser.add_argument("--register-db", action="store_true")
    parser.add_argument("--resume-from", default=None)
    parser.add_argument("--visualize-dir", default=None, help="Directory to save periodic rollout GIFs during training")
    args = parser.parse_args()

    result = train_rl_agent(
        algorithm=args.algo,
        total_timesteps=args.timesteps,
        n_envs=args.n_envs,
        output_dir=args.output_dir,
        tensorboard_log=args.tensorboard_log,
        model_name=args.model_name,
        version=args.version,
        seed=args.seed,
        domain_randomization=not args.no_domain_rand,
        continuous=args.continuous,
        max_steps=args.max_steps,
        eval_freq=args.eval_freq,
        n_eval_episodes=args.eval_episodes,
        device=args.device,
        use_subproc=not args.no_subproc,
        register_db=args.register_db,
        resume_from=args.resume_from,
        visualize_dir=args.visualize_dir,
    )
    print(
        f"[{result.algorithm}] Saved {result.checkpoint_path} | "
        f"success_rate={result.eval_metrics.success_rate:.2%}, "
        f"collision_rate={result.eval_metrics.collision_rate:.2%}, "
        f"mean_reward={result.eval_metrics.mean_reward:.2f}"
    )


if __name__ == "__main__":
    main()
