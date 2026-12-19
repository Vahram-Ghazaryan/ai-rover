"""2D top-down trajectory + first-person camera visualizer for Phase 3 RL rollouts."""

from __future__ import annotations

import argparse
import math
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image

from ml.phase3_rl.eval_rl import load_sb3_model
from ml.phase3_rl.rover_env import RoverGymEnv

_ACTION_LABELS: dict[int, str] = {
    0: "FORWARD",
    1: "LEFT",
    2: "RIGHT",
    3: "STOP",
}


def _world_to_px(x_m: float, y_m: float, arena_size_m: float, panel_size: int) -> tuple[int, int]:
    """Convert arena meters (origin bottom-left) to image pixels (origin top-left)."""
    px = round((x_m / max(1e-3, arena_size_m)) * panel_size)
    py = round((1.0 - (y_m / max(1e-3, arena_size_m))) * panel_size)
    return (
        max(0, min(panel_size - 1, px)),
        max(0, min(panel_size - 1, py)),
    )


def render_topdown_map(
    env: RoverGymEnv,
    trajectory: list[tuple[float, float]],
    panel_size: int = 336,
) -> np.ndarray:
    """Render a 2D top-down RGB map of the arena, obstacles, goal, and rover path."""
    canvas = np.full((panel_size, panel_size, 3), (15, 23, 42), dtype=np.uint8)  # slate-900
    size_m = env.arena_size_m

    # 1-meter grid lines
    for m in range(1, int(size_m)):
        gx, gy = _world_to_px(float(m), float(m), size_m, panel_size)
        cv2.line(canvas, (gx, 0), (gx, panel_size - 1), (30, 41, 59), 1)
        cv2.line(canvas, (0, gy), (panel_size - 1, gy), (30, 41, 59), 1)

    # Arena border
    cv2.rectangle(canvas, (0, 0), (panel_size - 1, panel_size - 1), (71, 85, 105), 2)

    if env._world is not None:
        for obj in env._world.objects:
            if not obj.solid:
                continue
            x0, y0 = _world_to_px(obj.x - obj.width * 0.5, obj.y + obj.depth * 0.5, size_m, panel_size)
            x1, y1 = _world_to_px(obj.x + obj.width * 0.5, obj.y - obj.depth * 0.5, size_m, panel_size)
            b, g, r = obj.color_bgr
            cv2.rectangle(canvas, (x0, y0), (x1, y1), (int(r), int(g), int(b)), -1)
            cv2.rectangle(canvas, (x0, y0), (x1, y1), (226, 232, 240), 1)

    # Goal beacon + tolerance circle
    gx, gy = _world_to_px(env._goal_x, env._goal_y, size_m, panel_size)
    tol_px = max(4, round((env.goal_tolerance_m / max(1e-3, size_m)) * panel_size))
    cv2.circle(canvas, (gx, gy), tol_px, (16, 185, 129), 1)
    cv2.circle(canvas, (gx, gy), 5, (52, 211, 153), -1)

    # Trajectory polyline
    if len(trajectory) >= 2:
        pts = np.array(
            [_world_to_px(px, py, size_m, panel_size) for px, py in trajectory],
            dtype=np.int32,
        )
        cv2.polylines(canvas, [pts], isClosed=False, color=(56, 189, 248), thickness=2)

    # Rover pose & heading arrow
    if env._physics is not None:
        rx, ry = _world_to_px(env._physics.x, env._physics.y, size_m, panel_size)
        hx = env._physics.x + 0.30 * math.cos(env._physics.theta)
        hy = env._physics.y + 0.30 * math.sin(env._physics.theta)
        hpx, hpy = _world_to_px(hx, hy, size_m, panel_size)
        cv2.circle(canvas, (rx, ry), 7, (248, 250, 252), -1)
        cv2.circle(canvas, (rx, ry), 7, (59, 130, 246), 2)
        cv2.arrowedLine(canvas, (rx, ry), (hpx, hpy), (250, 204, 21), 2, tipLength=0.4)

    cv2.putText(
        canvas,
        "2D TOP-DOWN MAP",
        (10, 20),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.5,
        (148, 163, 184),
        1,
        cv2.LINE_AA,
    )
    return canvas


def compose_eval_frame(
    env: RoverGymEnv,
    obs: dict[str, np.ndarray],
    trajectory: list[tuple[float, float]],
    episode_idx: int,
    step_idx: int,
    total_reward: float,
    action_label: str,
    panel_size: int = 336,
) -> np.ndarray:
    """Combine upscaled first-person camera view and 2D top-down map side-by-side."""
    cam_rgb = cv2.resize(obs["image"], (panel_size, panel_size), interpolation=cv2.INTER_NEAREST)

    dist_cm = float(obs["telemetry"][0]) * 400.0
    goal_m = float(obs["telemetry"][3]) * math.hypot(env.arena_size_m, env.arena_size_m)

    # Dark translucent HUD strip at top of camera panel
    overlay = cam_rgb.copy()
    cv2.rectangle(overlay, (0, 0), (panel_size, 56), (15, 23, 42), -1)
    cam_rgb = cv2.addWeighted(overlay, 0.72, cam_rgb, 0.28, 0)

    cv2.putText(
        cam_rgb,
        f"EP {episode_idx + 1} | STEP {step_idx:03d} | {action_label}",
        (10, 20),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.48,
        (248, 250, 252),
        1,
        cv2.LINE_AA,
    )
    cv2.putText(
        cam_rgb,
        f"R: {total_reward:+.1f} | Sonar: {dist_cm:.0f}cm | Goal: {goal_m:.2f}m",
        (10, 42),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.45,
        (52, 211, 153) if dist_cm >= 20.0 else (248, 113, 113),
        1,
        cv2.LINE_AA,
    )

    topdown_rgb = render_topdown_map(env, trajectory, panel_size=panel_size)
    return np.hstack([cam_rgb, topdown_rgb])


def _format_action_label(action: Any, continuous: bool) -> str:
    if continuous:
        arr = np.asarray(action, dtype=np.float32).reshape(2)
        return f"L:{arr[0]:+.2f} R:{arr[1]:+.2f}"
    return _ACTION_LABELS.get(int(action), "STOP")


def save_frames_media(frames_rgb: list[np.ndarray], output_path: str | Path, fps: int = 12) -> Path:
    """Save RGB frames as an animated GIF (.gif) or MP4 video (.mp4)."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    if not frames_rgb:
        raise ValueError("Cannot save media from an empty frame list")

    if out.suffix.lower() == ".mp4":
        h, w, _ = frames_rgb[0].shape
        writer = cv2.VideoWriter(
            str(out),
            cv2.VideoWriter_fourcc(*"mp4v"),
            float(fps),
            (w, h),
        )
        try:
            for frame in frames_rgb:
                writer.write(cv2.cvtColor(frame, cv2.COLOR_RGB2BGR))
        finally:
            writer.release()
    else:
        pil_frames = [Image.fromarray(frame) for frame in frames_rgb]
        duration_ms = max(20, round(1000.0 / max(1, fps)))
        pil_frames[0].save(
            str(out),
            save_all=True,
            append_images=pil_frames[1:],
            duration=duration_ms,
            loop=0,
        )
    return out


def record_policy_rollout(
    model: Any,
    output_path: str | Path,
    episodes: int = 1,
    seed: int = 1000,
    domain_randomization: bool = True,
    continuous: bool = False,
    max_steps: int = 300,
    fps: int = 12,
    deterministic: bool = True,
    frame_stride: int = 1,
) -> Path:
    """Run RL policy rollouts in RoverGymEnv and save side-by-side camera + 2D map media."""
    env = RoverGymEnv(
        domain_randomization=domain_randomization,
        continuous=continuous,
        max_steps=max_steps,
    )
    frames: list[np.ndarray] = []
    stride = max(1, frame_stride)

    try:
        for ep in range(episodes):
            obs, _ = env.reset(seed=seed + ep)
            trajectory: list[tuple[float, float]] = []
            if env._physics is not None:
                trajectory.append((env._physics.x, env._physics.y))

            total_reward = 0.0
            step_idx = 0
            terminated = False
            truncated = False

            frames.append(
                compose_eval_frame(
                    env, obs, trajectory, ep, step_idx, total_reward, "START"
                )
            )

            while not (terminated or truncated):
                action, _ = model.predict(obs, deterministic=deterministic)
                obs, reward, terminated, truncated, _info = env.step(action)
                total_reward += float(reward)
                step_idx += 1
                if env._physics is not None:
                    trajectory.append((env._physics.x, env._physics.y))

                if step_idx % stride == 0 or terminated or truncated:
                    frames.append(
                        compose_eval_frame(
                            env,
                            obs,
                            trajectory,
                            ep,
                            step_idx,
                            total_reward,
                            _format_action_label(action, continuous),
                        )
                    )
    finally:
        env.close()

    return save_frames_media(frames, output_path=output_path, fps=fps)


def main() -> None:
    parser = argparse.ArgumentParser(description="Visualize Phase 3 RL rollout as GIF or MP4")
    parser.add_argument("--model-path", required=True, help="Path to SB3 .zip checkpoint")
    parser.add_argument("--algo", choices=["ppo", "dqn"], default=None)
    parser.add_argument("--output", default="ml/logs/phase3_rl/rollout.gif")
    parser.add_argument("--episodes", type=int, default=2)
    parser.add_argument("--seed", type=int, default=1000)
    parser.add_argument("--no-domain-rand", action="store_true")
    parser.add_argument("--continuous", action="store_true")
    parser.add_argument("--max-steps", type=int, default=300)
    parser.add_argument("--fps", type=int, default=12)
    parser.add_argument("--stride", type=int, default=1)
    parser.add_argument("--device", default="cpu")
    args = parser.parse_args()

    model, _algo = load_sb3_model(args.model_path, algorithm=args.algo, device=args.device)
    out = record_policy_rollout(
        model=model,
        output_path=args.output,
        episodes=args.episodes,
        seed=args.seed,
        domain_randomization=not args.no_domain_rand,
        continuous=args.continuous,
        max_steps=args.max_steps,
        fps=args.fps,
        frame_stride=args.stride,
    )
    print(f"Saved RL rollout visualization to {out}")


if __name__ == "__main__":
    main()
