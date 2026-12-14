"""Automated virtual expert trajectory generator for Phase 2 Behavioral Cloning."""

from __future__ import annotations

import argparse
import json
import math
import random
from datetime import UTC, datetime
from pathlib import Path

import cv2
import numpy as np
from rover_sim.arenas import build_indoor_lab_arena, build_mars_yard_arena
from rover_sim.firmware_logic import VirtualFirmware
from rover_sim.physics import RoverChassisParams, RoverPhysics
from rover_sim.renderer import CameraRenderer
from rover_sim.sensors import VirtualUltrasonic
from rover_sim.world import ArenaWorld, SceneObject

TERRAIN_TYPES = ("smooth", "rough", "sand")
TERRAIN_CRUISE_SPEED = {
    "smooth": 60,
    "rough": 45,
    "sand": 38,
}


def _build_randomized_arena(rng: random.Random, arena_kind: str) -> tuple[ArenaWorld, bool]:
    """Create a base arena with randomized extra obstacles and return (world, mars_theme)."""
    mars_theme = arena_kind == "mars_yard"
    world = build_mars_yard_arena() if mars_theme else build_indoor_lab_arena()

    # Randomize rover spawn slightly within safe region
    world.spawn_x = rng.uniform(0.9, 1.8)
    world.spawn_y = rng.uniform(2.0, 6.0)
    world.spawn_theta = rng.uniform(-math.pi / 3, math.pi / 3)

    kinds = ["rock", "box"] if mars_theme else ["box", "chair", "potted_plant", "person"]
    colors = {
        "rock": (70, 90, 140),
        "box": (85, 135, 185),
        "chair": (60, 110, 165),
        "potted_plant": (50, 150, 50),
        "person": (180, 120, 60),
    }

    for _ in range(rng.randint(3, 6)):
        kind = rng.choice(kinds)
        ox = rng.uniform(1.2, world.width_m - 1.0)
        oy = rng.uniform(1.0, world.height_m - 1.0)
        if math.hypot(ox - world.spawn_x, oy - world.spawn_y) < 1.1:
            continue
        size = rng.uniform(0.35, 0.65)
        height = 1.65 if kind == "person" else rng.uniform(0.45, 1.05)
        world.objects.append(
            SceneObject(
                kind=kind,
                x=ox,
                y=oy,
                width=size,
                depth=size,
                height=height,
                color_bgr=colors[kind],
            )
        )
    return world, mars_theme


def _terrain_at_position(x: float, y: float, mars_theme: bool) -> str:
    """Deterministic spatial terrain zones so the rover traverses smooth, rough, and sand."""
    if not mars_theme:
        if x > 5.0:
            return "rough"
        return "smooth"
    if (int(x * 0.6) + int(y * 0.6)) % 3 == 0:
        return "sand"
    if y > 4.2:
        return "rough"
    return "smooth"


def _apply_terrain_visual_tint(frame_bgr: np.ndarray, terrain_type: str) -> np.ndarray:
    """Apply subtle ground-plane texture/tint matching terrain_type for CNN terrain classification."""
    if terrain_type == "smooth":
        return frame_bgr
    out = frame_bgr.copy()
    h = out.shape[0]
    ground = out[h // 2 :, :, :].astype(np.int16)
    if terrain_type == "sand":
        # Warm sandy tint on lower half
        ground[:, :, 0] = np.clip(ground[:, :, 0] - 12, 0, 255)
        ground[:, :, 1] = np.clip(ground[:, :, 1] + 10, 0, 255)
        ground[:, :, 2] = np.clip(ground[:, :, 2] + 22, 0, 255)
    elif terrain_type == "rough":
        # Darker high-contrast rocky floor
        ground = np.clip(ground - 18, 0, 255)
    out[h // 2 :, :, :] = ground.astype(np.uint8)
    return out


class VirtualExpertOracle:
    """Multi-ray oracle policy producing smooth, collision-free expert trajectories."""

    def __init__(self) -> None:
        self._reverse_steps = 0
        self._turn_steps = 0
        self._turn_dir = "left"

    def compute_action(
        self,
        world: ArenaWorld,
        physics: RoverPhysics,
        distance_cm: float,
        terrain_type: str,
    ) -> tuple[str, int]:
        if self._reverse_steps > 0:
            self._reverse_steps -= 1
            return "backward", 45
        if self._turn_steps > 0:
            self._turn_steps -= 1
            return self._turn_dir, 55

        # Cast 5 forward-looking rays
        angles = (-0.60, -0.30, 0.0, 0.30, 0.60)
        dists = [
            world.raycast(physics.x, physics.y, physics.theta + a, max_range_m=3.5)[0]
            for a in angles
        ]
        left_clear = min(dists[0], dists[1])
        center_clear = dists[2]
        right_clear = min(dists[3], dists[4])

        if distance_cm < 22.0 or center_clear < 0.30:
            self._reverse_steps = 3
            self._turn_steps = 4
            self._turn_dir = "left" if left_clear >= right_clear else "right"
            return "backward", 45

        if center_clear < 0.90 or dists[1] < 0.55 or dists[3] < 0.55:
            turn_dir = "left" if left_clear >= right_clear else "right"
            return turn_dir, 50

        return "forward", TERRAIN_CRUISE_SPEED.get(terrain_type, 60)


def collect_expert_dataset(
    output_dir: str | Path = "ml/datasets",
    episodes: int = 20,
    steps_per_episode: int = 500,
    arena: str = "mixed",
    seed: int = 42,
    session_name: str | None = None,
) -> Path:
    """Run headless virtual episodes and save DatasetLogger-compatible frames + samples.jsonl."""
    rng = random.Random(seed)
    base_dir = Path(output_dir)
    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    run_dir = base_dir / (session_name or f"expert_{stamp}")
    frames_dir = run_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = run_dir / "samples.jsonl"

    sample_idx = 0
    dt = 0.02  # 50 Hz physics
    record_every = 5  # 10 Hz dataset sampling

    with jsonl_path.open("w", encoding="utf-8") as jf:
        for ep in range(episodes):
            if arena == "mixed":
                ep_arena = "mars_yard" if ep % 2 == 1 else "indoor_lab"
            else:
                ep_arena = arena

            world, mars_theme = _build_randomized_arena(rng, ep_arena)
            params = RoverChassisParams(
                left_motor_gain=1.0,
                right_motor_gain=rng.uniform(0.94, 1.02),
            )
            physics = RoverPhysics(world=world, params=params)
            ultrasonic = VirtualUltrasonic(noise_std_cm=0.4)
            firmware = VirtualFirmware(physics=physics, ultrasonic=ultrasonic)
            renderer = CameraRenderer(width=320, height=240, mars_theme=mars_theme)
            oracle = VirtualExpertOracle()

            for step in range(steps_per_episode):
                telem = firmware.tick(dt=dt)
                terrain_type = _terrain_at_position(physics.x, physics.y, mars_theme)
                direction, speed = oracle.compute_action(
                    world=world,
                    physics=physics,
                    distance_cm=float(telem["distance_cm"]),
                    terrain_type=terrain_type,
                )
                firmware.apply_cmd(direction, speed)

                if step % record_every == 0:
                    sample_idx += 1
                    frame_bgr = renderer.render_bgr(physics, world)
                    frame_bgr = _apply_terrain_visual_tint(frame_bgr, terrain_type)
                    rel_frame = f"frames/{sample_idx:06d}.jpg"
                    cv2.imwrite(
                        str(run_dir / rel_frame),
                        frame_bgr,
                        [int(cv2.IMWRITE_JPEG_QUALITY), 88],
                    )
                    record = {
                        "frame": rel_frame,
                        "ts_ms": int(telem["ts_ms"]),
                        "distance_cm": round(float(telem["distance_cm"]), 2),
                        "left_tps": round(float(telem["left_tps"]), 2),
                        "right_tps": round(float(telem["right_tps"]), 2),
                        "direction": direction,
                        "speed": int(speed),
                        "mode": "EXPERT",
                        "terrain_type": terrain_type,
                        "episode_id": ep,
                    }
                    jf.write(json.dumps(record) + "\n")

            renderer.close()

    return run_dir


def main() -> None:
    parser = argparse.ArgumentParser(description="Collect virtual expert driving dataset")
    parser.add_argument("--output-dir", default="ml/datasets")
    parser.add_argument("--episodes", type=int, default=20)
    parser.add_argument("--steps-per-episode", type=int, default=500)
    parser.add_argument("--arena", choices=["mixed", "indoor_lab", "mars_yard"], default="mixed")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--session-name", default=None)
    args = parser.parse_args()

    out = collect_expert_dataset(
        output_dir=args.output_dir,
        episodes=args.episodes,
        steps_per_episode=args.steps_per_episode,
        arena=args.arena,
        seed=args.seed,
        session_name=args.session_name,
    )
    print(f"Collected virtual expert dataset at: {out}")


if __name__ == "__main__":
    main()
