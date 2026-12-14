"""Multi-modal PyTorch Dataset for Phase 2 Behavioral Cloning (224x224 RGB + Telemetry)."""

from __future__ import annotations

import json
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import torch
from torch.utils.data import Dataset
from torchvision import transforms

DIRECTIONS: tuple[str, ...] = ("forward", "left", "right", "backward", "stop")
DIRECTION_TO_IDX: dict[str, int] = {d: i for i, d in enumerate(DIRECTIONS)}

TERRAIN_CLASSES: tuple[str, ...] = ("smooth", "rough", "sand")
TERRAIN_TO_IDX: dict[str, int] = {t: i for i, t in enumerate(TERRAIN_CLASSES)}

IMAGENET_MEAN = (0.485, 0.456, 0.406)
IMAGENET_STD = (0.229, 0.224, 0.225)


@dataclass(slots=True)
class SampleRecord:
    """Single synchronized frame + telemetry + action + terrain sample."""

    image_path: Path
    distance_cm: float
    left_tps: float
    right_tps: float
    action_idx: int
    speed_norm: float
    terrain_idx: int
    episode_id: int


def load_sample_records(dataset_dirs: list[str | Path]) -> list[SampleRecord]:
    """Load all valid samples from one or more DatasetLogger / expert dataset directories."""
    records: list[SampleRecord] = []
    for ds_dir in dataset_dirs:
        root = Path(ds_dir)
        jsonl_path = root / "samples.jsonl"
        if not jsonl_path.exists():
            continue
        with jsonl_path.open("r", encoding="utf-8") as f:
            for line_idx, line in enumerate(f):
                line = line.strip()
                if not line:
                    continue
                row: dict[str, Any] = json.loads(line)
                direction = str(row.get("direction", "stop")).lower()
                if direction not in DIRECTION_TO_IDX:
                    continue
                img_path = root / str(row["frame"])
                if not img_path.exists():
                    continue
                terrain = str(row.get("terrain_type", "smooth")).lower()
                terrain_idx = TERRAIN_TO_IDX.get(terrain, 0)
                speed_val = max(0.0, min(100.0, float(row.get("speed", 0)))) / 100.0
                records.append(
                    SampleRecord(
                        image_path=img_path,
                        distance_cm=float(row.get("distance_cm", 0.0)),
                        left_tps=float(row.get("left_tps", 0.0)),
                        right_tps=float(row.get("right_tps", 0.0)),
                        action_idx=DIRECTION_TO_IDX[direction],
                        speed_norm=speed_val,
                        terrain_idx=terrain_idx,
                        episode_id=int(row.get("episode_id", line_idx // 100)),
                    )
                )
    return records


def split_samples_by_episode(
    records: list[SampleRecord],
    val_ratio: float = 0.2,
    seed: int = 42,
) -> tuple[list[SampleRecord], list[SampleRecord]]:
    """Split samples into train/val sets held out by episode_id when multiple episodes exist."""
    if not records:
        return [], []
    episodes = sorted({r.episode_id for r in records})
    rng = random.Random(seed)
    if len(episodes) >= 2:
        ep_list = list(episodes)
        rng.shuffle(ep_list)
        n_val = max(1, round(len(ep_list) * val_ratio))
        val_eps = set(ep_list[:n_val])
        train_recs = [r for r in records if r.episode_id not in val_eps]
        val_recs = [r for r in records if r.episode_id in val_eps]
        if train_recs and val_recs:
            return train_recs, val_recs

    # Fallback: sample-level shuffle split
    shuffled = list(records)
    rng.shuffle(shuffled)
    split_idx = max(1, round(len(shuffled) * (1.0 - val_ratio)))
    return shuffled[:split_idx], shuffled[split_idx:]


class BehavioralCloningDataset(Dataset):
    """Multi-modal dataset returning (image_tensor, telemetry_tensor, action_idx, speed_norm, terrain_idx)."""

    def __init__(
        self,
        records: list[SampleRecord],
        image_size: int = 224,
        augment: bool = False,
    ) -> None:
        self.records = records
        self.image_size = image_size
        self.augment = augment

        tfms: list[Any] = [transforms.ToPILImage(), transforms.Resize((image_size, image_size))]
        if augment:
            tfms.append(
                transforms.ColorJitter(brightness=0.25, contrast=0.25, saturation=0.2, hue=0.05)
            )
            tfms.append(transforms.RandomApply([transforms.GaussianBlur(kernel_size=3)], p=0.2))
        tfms.extend([transforms.ToTensor(), transforms.Normalize(IMAGENET_MEAN, IMAGENET_STD)])
        self.transform = transforms.Compose(tfms)

    def __len__(self) -> int:
        return len(self.records)

    def __getitem__(
        self, idx: int
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
        rec = self.records[idx]
        bgr = cv2.imread(str(rec.image_path), cv2.IMREAD_COLOR)
        if bgr is None:
            rgb = np.zeros((self.image_size, self.image_size, 3), dtype=np.uint8)
        else:
            rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)

        if self.augment and random.random() < 0.25:
            noise = np.random.normal(0.0, 5.0, rgb.shape).astype(np.float32)
            rgb = np.clip(rgb.astype(np.float32) + noise, 0, 255).astype(np.uint8)

        img_tensor = self.transform(rgb)
        telem_tensor = torch.tensor(
            [
                max(0.0, min(1.0, rec.distance_cm / 400.0)),
                max(0.0, min(1.5, rec.left_tps / 60.0)),
                max(0.0, min(1.5, rec.right_tps / 60.0)),
            ],
            dtype=torch.float32,
        )
        action_tensor = torch.tensor(rec.action_idx, dtype=torch.long)
        speed_tensor = torch.tensor(rec.speed_norm, dtype=torch.float32)
        terrain_tensor = torch.tensor(rec.terrain_idx, dtype=torch.long)
        return img_tensor, telem_tensor, action_tensor, speed_tensor, terrain_tensor
