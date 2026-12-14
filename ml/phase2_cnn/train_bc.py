"""Training and export pipeline for Phase 2 Behavioral Cloning CNN models."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import torch
from torch import nn
from torch.utils.data import DataLoader

from ml.phase2_cnn.dataset import (
    DIRECTIONS,
    TERRAIN_CLASSES,
    BehavioralCloningDataset,
    load_sample_records,
    split_samples_by_episode,
)
from ml.phase2_cnn.models import SUPPORTED_BACKBONES, BehavioralCloningNet


@dataclass(slots=True)
class TrainingMetrics:
    """Summary metrics from a Behavioral Cloning training run."""

    best_val_acc: float
    best_val_speed_mae: float
    best_val_terrain_acc: float
    best_val_loss: float
    checkpoint_path: Path
    torchscript_path: Path
    onnx_path: Path | None
    train_samples: int
    val_samples: int


def select_device(requested: str = "auto") -> torch.device:
    if requested != "auto":
        return torch.device(requested)
    if torch.cuda.is_available():
        return torch.device("cuda")
    if hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
        return torch.device("mps")
    return torch.device("cpu")


def _compute_action_weights(action_indices: list[int], num_classes: int) -> torch.Tensor:
    counts = torch.bincount(torch.tensor(action_indices, dtype=torch.long), minlength=num_classes).float()
    counts = torch.clamp(counts, min=1.0)
    weights = counts.sum() / (num_classes * counts)
    return torch.clamp(weights, min=0.2, max=4.0)


def _export_artifacts(
    model: BehavioralCloningNet,
    output_dir: Path,
    model_name: str,
) -> tuple[Path, Path | None]:
    model_cpu = model.to("cpu").eval()
    dummy_img = torch.randn(1, 3, 224, 224)
    dummy_tel = torch.tensor([[0.25, 0.5, 0.5]], dtype=torch.float32)

    ts_path = output_dir / f"{model_name}.ts.pt"
    traced = torch.jit.trace(model_cpu, (dummy_img, dummy_tel))
    traced.save(str(ts_path))

    onnx_path: Path | None = None
    try:
        import onnx  # noqa: F401

        candidate = output_dir / f"{model_name}.onnx"
        torch.onnx.export(
            model_cpu,
            (dummy_img, dummy_tel),
            str(candidate),
            input_names=["image", "telemetry"],
            output_names=["action_logits", "speed_pred", "terrain_logits"],
            dynamic_axes={
                "image": {0: "batch"},
                "telemetry": {0: "batch"},
                "action_logits": {0: "batch"},
                "speed_pred": {0: "batch"},
                "terrain_logits": {0: "batch"},
            },
            opset_version=17,
        )
        onnx_path = candidate
    except ImportError:
        onnx_path = None

    return ts_path, onnx_path


async def _register_model_in_db(
    name: str,
    version: str,
    weights_path: str,
    metrics: dict[str, Any],
) -> None:
    from app.db.engine import async_session_factory
    from app.db.models import AIModel

    async with async_session_factory() as session:
        row = AIModel(
            name=name,
            phase="CNN_BC",
            version=version,
            weights_path=weights_path,
            metrics=metrics,
            is_active=False,
        )
        session.add(row)
        await session.commit()


def train_behavioral_cloning(
    dataset_dirs: list[str | Path],
    backbone: str = "mobilenet_v3_small",
    epochs: int = 10,
    batch_size: int = 32,
    lr: float = 3e-4,
    output_dir: str | Path = "ml/weights",
    model_name: str = "bc_mobilenetv3_v1",
    pretrained: bool = False,
    device_name: str = "auto",
    seed: int = 42,
    register_db: bool = False,
) -> TrainingMetrics:
    """Train BehavioralCloningNet and export PyTorch + TorchScript (+ ONNX if available)."""
    torch.manual_seed(seed)
    records = load_sample_records(dataset_dirs)
    if not records:
        raise ValueError(f"No valid samples found in: {dataset_dirs}")

    train_recs, val_recs = split_samples_by_episode(records, val_ratio=0.2, seed=seed)
    train_ds = BehavioralCloningDataset(train_recs, augment=True)
    val_ds = BehavioralCloningDataset(val_recs, augment=False)

    train_loader = DataLoader(train_ds, batch_size=batch_size, shuffle=True, num_workers=0)
    val_loader = DataLoader(val_ds, batch_size=batch_size, shuffle=False, num_workers=0)

    device = select_device(device_name)
    model = BehavioralCloningNet(
        backbone=backbone,
        num_actions=len(DIRECTIONS),
        num_terrains=len(TERRAIN_CLASSES),
        pretrained=pretrained,
    ).to(device)

    action_weights = _compute_action_weights(
        [r.action_idx for r in train_recs], len(DIRECTIONS)
    ).to(device)
    action_loss_fn = nn.CrossEntropyLoss(weight=action_weights)
    speed_loss_fn = nn.MSELoss()
    terrain_loss_fn = nn.CrossEntropyLoss()

    optimizer = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-4)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=max(1, epochs))

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ckpt_path = out_dir / f"{model_name}.pt"

    best_val_acc = -1.0
    best_val_speed_mae = 1.0
    best_val_terrain_acc = 0.0
    best_val_loss = float("inf")

    for epoch in range(1, epochs + 1):
        model.train()
        for img, tel, act, spd, ter in train_loader:
            img, tel = img.to(device), tel.to(device)
            act, spd, ter = act.to(device), spd.to(device), ter.to(device)

            optimizer.zero_grad()
            act_logits, spd_pred, ter_logits = model(img, tel)
            loss = (
                action_loss_fn(act_logits, act)
                + 0.5 * speed_loss_fn(spd_pred, spd)
                + 0.3 * terrain_loss_fn(ter_logits, ter)
            )
            loss.backward()
            optimizer.step()

        scheduler.step()

        # Validation
        model.eval()
        val_loss = 0.0
        act_correct = 0
        ter_correct = 0
        spd_abs_err = 0.0
        total_val = 0

        with torch.no_grad():
            for img, tel, act, spd, ter in val_loader:
                img, tel = img.to(device), tel.to(device)
                act, spd, ter = act.to(device), spd.to(device), ter.to(device)

                act_logits, spd_pred, ter_logits = model(img, tel)
                loss = (
                    action_loss_fn(act_logits, act)
                    + 0.5 * speed_loss_fn(spd_pred, spd)
                    + 0.3 * terrain_loss_fn(ter_logits, ter)
                )
                bs = img.size(0)
                val_loss += float(loss.item()) * bs
                act_correct += int((act_logits.argmax(dim=1) == act).sum().item())
                ter_correct += int((ter_logits.argmax(dim=1) == ter).sum().item())
                spd_abs_err += float(torch.abs(spd_pred - spd).sum().item())
                total_val += bs

        mean_val_loss = val_loss / max(1, total_val)
        val_acc = act_correct / max(1, total_val)
        val_ter_acc = ter_correct / max(1, total_val)
        val_spd_mae = spd_abs_err / max(1, total_val)

        print(
            f"Epoch {epoch:02d}/{epochs:02d} | val_loss={mean_val_loss:.4f} "
            f"| val_acc={val_acc:.3f} | val_terrain_acc={val_ter_acc:.3f} "
            f"| val_speed_mae={val_spd_mae:.3f}"
        )

        if val_acc >= best_val_acc:
            best_val_acc = val_acc
            best_val_speed_mae = val_spd_mae
            best_val_terrain_acc = val_ter_acc
            best_val_loss = mean_val_loss
            torch.save(
                {
                    "backbone": backbone,
                    "state_dict": model.state_dict(),
                    "directions": DIRECTIONS,
                    "terrains": TERRAIN_CLASSES,
                    "val_acc": best_val_acc,
                    "val_speed_mae": best_val_speed_mae,
                    "val_terrain_acc": best_val_terrain_acc,
                },
                ckpt_path,
            )

    # Reload best weights and export TorchScript (+ ONNX if available)
    best_state = torch.load(ckpt_path, map_location="cpu", weights_only=False)
    export_model = BehavioralCloningNet(
        backbone=backbone,
        num_actions=len(DIRECTIONS),
        num_terrains=len(TERRAIN_CLASSES),
        pretrained=False,
    )
    export_model.load_state_dict(best_state["state_dict"])
    ts_path, onnx_path = _export_artifacts(export_model, out_dir, model_name)

    if register_db:
        with contextlib.suppress(Exception):
            asyncio.run(
                _register_model_in_db(
                    name=model_name,
                    version=backbone,
                    weights_path=str(onnx_path or ts_path),
                    metrics={
                        "val_acc": round(best_val_acc, 4),
                        "val_speed_mae": round(best_val_speed_mae, 4),
                        "val_terrain_acc": round(best_val_terrain_acc, 4),
                        "val_loss": round(best_val_loss, 4),
                    },
                )
            )

    return TrainingMetrics(
        best_val_acc=best_val_acc,
        best_val_speed_mae=best_val_speed_mae,
        best_val_terrain_acc=best_val_terrain_acc,
        best_val_loss=best_val_loss,
        checkpoint_path=ckpt_path,
        torchscript_path=ts_path,
        onnx_path=onnx_path,
        train_samples=len(train_recs),
        val_samples=len(val_recs),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Train Phase 2 Behavioral Cloning CNN")
    parser.add_argument("--dataset-dir", nargs="+", required=True, help="Dataset directory path(s)")
    parser.add_argument("--backbone", choices=SUPPORTED_BACKBONES, default="mobilenet_v3_small")
    parser.add_argument("--epochs", type=int, default=10)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--lr", type=float, default=3e-4)
    parser.add_argument("--output-dir", default="ml/weights")
    parser.add_argument("--model-name", default="bc_mobilenetv3_v1")
    parser.add_argument("--pretrained", action="store_true")
    parser.add_argument("--device", default="auto")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--register-db", action="store_true")
    args = parser.parse_args()

    metrics = train_behavioral_cloning(
        dataset_dirs=args.dataset_dir,
        backbone=args.backbone,
        epochs=args.epochs,
        batch_size=args.batch_size,
        lr=args.lr,
        output_dir=args.output_dir,
        model_name=args.model_name,
        pretrained=args.pretrained,
        device_name=args.device,
        seed=args.seed,
        register_db=args.register_db,
    )
    print(
        f"Training complete: val_acc={metrics.best_val_acc:.3f}, "
        f"ts={metrics.torchscript_path}, onnx={metrics.onnx_path}"
    )


if __name__ == "__main__":
    main()
