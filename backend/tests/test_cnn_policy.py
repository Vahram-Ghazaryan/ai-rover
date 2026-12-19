"""Unit tests for ROV-017: BehavioralCloningPolicy live inference and terrain-adaptive speed."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import torch
from torch import nn

from app.navigation.base import Observation
from app.navigation.cnn_policy import (
    BehavioralCloningPolicy,
    preprocess_frame_bgr,
    preprocess_telemetry,
)


class _StubBCModel(nn.Module):
    """Lightweight deterministic model returning fixed action, speed, and terrain outputs."""

    def __init__(self, action_idx: int, speed_val: float, terrain_idx: int) -> None:
        super().__init__()
        self.register_buffer("act_logits", torch.full((1, 5), -5.0))
        self.act_logits[0, action_idx] = 5.0
        self.register_buffer("spd_val", torch.tensor([speed_val], dtype=torch.float32))
        self.register_buffer("ter_logits", torch.full((1, 3), -5.0))
        self.ter_logits[0, terrain_idx] = 5.0

    def forward(
        self, image: torch.Tensor, telemetry: torch.Tensor
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        bs = image.shape[0]
        return (
            self.act_logits.expand(bs, -1),
            self.spd_val.expand(bs),
            self.ter_logits.expand(bs, -1),
        )


def _export_stub(path: Path, action_idx: int, speed_val: float, terrain_idx: int) -> Path:
    model = _StubBCModel(action_idx, speed_val, terrain_idx).eval()
    dummy_img = torch.zeros(1, 3, 224, 224)
    dummy_tel = torch.zeros(1, 3)
    traced = torch.jit.trace(model, (dummy_img, dummy_tel))
    traced.save(str(path))
    return path


def test_unloaded_policy_returns_stop() -> None:
    policy = BehavioralCloningPolicy()
    assert not policy.is_loaded
    obs = Observation(
        frame_bgr=np.zeros((240, 320, 3), dtype=np.uint8),
        distance_cm=120.0,
        left_tps=10.0,
        right_tps=10.0,
    )
    action = policy.compute_action(obs)
    assert action.direction == "stop"
    assert action.speed == 0


def test_preprocess_shapes_and_normalization() -> None:
    frame = np.full((240, 320, 3), 128, dtype=np.uint8)
    arr = preprocess_frame_bgr(frame, image_size=224)
    assert arr.shape == (1, 3, 224, 224)
    assert arr.dtype == np.float32

    tel = preprocess_telemetry(distance_cm=600.0, left_tps=120.0, right_tps=-5.0)
    assert tel.shape == (1, 3)
    assert tel.dtype == np.float32
    assert float(tel[0, 0]) == 1.0
    assert float(tel[0, 1]) == 1.5
    assert float(tel[0, 2]) == 0.0


def test_terrain_adaptive_speed_and_hot_swap(tmp_path: Path) -> None:
    smooth_path = _export_stub(
        tmp_path / "smooth.ts.pt", action_idx=0, speed_val=0.8, terrain_idx=0
    )
    rough_path = _export_stub(tmp_path / "rough.ts.pt", action_idx=0, speed_val=0.8, terrain_idx=1)
    sand_path = _export_stub(tmp_path / "sand.ts.pt", action_idx=2, speed_val=0.8, terrain_idx=2)

    obs = Observation(
        frame_bgr=np.full((240, 320, 3), 120, dtype=np.uint8),
        distance_cm=100.0,
        left_tps=20.0,
        right_tps=20.0,
    )

    policy = BehavioralCloningPolicy(weights_path=smooth_path, device="cpu")
    assert policy.is_loaded
    a_smooth = policy.compute_action(obs)
    assert a_smooth.direction == "forward"
    assert policy.last_terrain == "smooth"

    assert policy.reload_weights(rough_path)
    a_rough = policy.compute_action(obs)
    assert a_rough.direction == "forward"
    assert policy.last_terrain == "rough"
    assert a_rough.speed < a_smooth.speed

    assert policy.reload_weights(sand_path)
    a_sand = policy.compute_action(obs)
    assert a_sand.direction == "right"
    assert policy.last_terrain == "sand"
    assert a_sand.speed < a_rough.speed


def test_ultrasonic_safety_reflex_overrides_forward(tmp_path: Path) -> None:
    fwd_path = _export_stub(tmp_path / "fwd.ts.pt", action_idx=0, speed_val=0.7, terrain_idx=0)
    back_path = _export_stub(tmp_path / "back.ts.pt", action_idx=3, speed_val=0.7, terrain_idx=0)

    policy = BehavioralCloningPolicy(weights_path=fwd_path, device="cpu")
    danger_obs = Observation(
        frame_bgr=np.zeros((240, 320, 3), dtype=np.uint8),
        distance_cm=12.0,
        emergency_stop=False,
    )
    assert policy.compute_action(danger_obs).direction == "stop"

    estop_obs = Observation(
        frame_bgr=np.zeros((240, 320, 3), dtype=np.uint8),
        distance_cm=80.0,
        emergency_stop=True,
    )
    assert policy.compute_action(estop_obs).direction == "stop"

    # Reverse escape must remain allowed even when emergency_stop is True
    assert policy.reload_weights(back_path)
    assert policy.compute_action(estop_obs).direction == "backward"
