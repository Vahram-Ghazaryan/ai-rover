"""Tests for ROV-016: Virtual Expert Collector, BehavioralCloningDataset, Models, and Training."""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import pytest
import torch

from ml.phase2_cnn.collect_virtual_expert import collect_expert_dataset
from ml.phase2_cnn.dataset import (
    BehavioralCloningDataset,
    load_sample_records,
    split_samples_by_episode,
)
from ml.phase2_cnn.models import SUPPORTED_BACKBONES, BehavioralCloningNet
from ml.phase2_cnn.train_bc import train_behavioral_cloning


@pytest.mark.parametrize("backbone", SUPPORTED_BACKBONES)
def test_supported_cnn_backbones_forward_shapes(backbone: str) -> None:
    model = BehavioralCloningNet(backbone=backbone, pretrained=False).eval()
    img = torch.randn(2, 3, 224, 224)
    tel = torch.tensor([[0.25, 0.5, 0.5], [0.8, 0.2, 0.2]], dtype=torch.float32)
    act_logits, spd_pred, ter_logits = model(img, tel)
    assert act_logits.shape == (2, 5)
    assert spd_pred.shape == (2,)
    assert ter_logits.shape == (2, 3)
    assert torch.all((spd_pred >= 0.0) & (spd_pred <= 1.0))


def test_collect_expert_dataset_and_train_bc(tmp_path: Path) -> None:
    ds_root = tmp_path / "datasets"
    weights_root = tmp_path / "weights"

    # 1. Collect multi-episode virtual expert dataset
    run_dir = collect_expert_dataset(
        output_dir=ds_root,
        episodes=6,
        steps_per_episode=150,  # 30 samples/episode -> 180 total samples
        arena="mixed",
        seed=7,
        session_name="expert_test",
    )

    jsonl_path = run_dir / "samples.jsonl"
    assert jsonl_path.exists()
    lines = jsonl_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 180

    required_keys = {
        "frame",
        "ts_ms",
        "distance_cm",
        "left_tps",
        "right_tps",
        "direction",
        "speed",
        "mode",
        "terrain_type",
    }
    first = json.loads(lines[0])
    assert required_keys.issubset(first.keys())
    img = cv2.imread(str(run_dir / first["frame"]))
    assert img is not None and img.shape == (240, 320, 3)

    # 2. Verify dataset loader & episode split
    records = load_sample_records([run_dir])
    assert len(records) == 180
    train_recs, val_recs = split_samples_by_episode(records, val_ratio=0.2, seed=7)
    assert len(train_recs) > 0 and len(val_recs) > 0
    ds = BehavioralCloningDataset(train_recs, augment=True)
    sample_img, sample_tel, sample_act, sample_spd, sample_ter = ds[0]
    assert sample_img.shape == (3, 224, 224)
    assert sample_tel.shape == (3,)
    assert sample_act.dtype == torch.long
    assert sample_spd.dtype == torch.float32
    assert sample_ter.dtype == torch.long

    # 3. Train MobileNetV3-Small and export TorchScript
    metrics = train_behavioral_cloning(
        dataset_dirs=[run_dir],
        backbone="mobilenet_v3_small",
        epochs=6,
        batch_size=32,
        lr=1e-3,
        output_dir=weights_root,
        model_name="bc_test_model",
        pretrained=False,
        device_name="cpu",
        seed=7,
    )
    assert metrics.checkpoint_path.exists()
    assert metrics.torchscript_path.exists()
    assert metrics.best_val_acc >= 0.85

    # 4. Verify exported TorchScript model runs inference cleanly
    loaded = torch.jit.load(str(metrics.torchscript_path))
    loaded.eval()
    with torch.no_grad():
        a_out, s_out, t_out = loaded(
            sample_img.unsqueeze(0),
            sample_tel.unsqueeze(0),
        )
    assert a_out.shape == (1, 5)
    assert s_out.shape == (1,)
    assert t_out.shape == (1, 3)
