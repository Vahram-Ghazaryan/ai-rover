"""Phase 2 BehavioralCloningPolicy: live CNN_BC inference adapter with terrain-adaptive speed."""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.state import RoverState
from app.navigation.base import BaseNavigationPolicy, ControlAction, Observation
from app.vision.detector import resolve_weights_path

logger = logging.getLogger(__name__)

DIRECTIONS: tuple[str, ...] = ("forward", "left", "right", "backward", "stop")
TERRAIN_CLASSES: tuple[str, ...] = ("smooth", "rough", "sand")

# Adaptive cruise speed multipliers per predicted terrain surface (FRD §11 Stage 5)
TERRAIN_SPEED_SCALE: dict[str, float] = {
    "smooth": 1.0,
    "rough": 0.72,
    "sand": 0.60,
}

_IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
_IMAGENET_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


def preprocess_frame_bgr(frame_bgr: np.ndarray, image_size: int = 224) -> np.ndarray:
    """Convert BGR frame into normalized NCHW float32 array (1, 3, H, W)."""
    resized = cv2.resize(frame_bgr, (image_size, image_size), interpolation=cv2.INTER_LINEAR)
    rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
    normalized = (rgb - _IMAGENET_MEAN) / _IMAGENET_STD
    chw = np.transpose(normalized, (2, 0, 1))
    return np.expand_dims(chw, axis=0).astype(np.float32, copy=False)


def preprocess_telemetry(
    distance_cm: float, left_tps: float, right_tps: float
) -> np.ndarray:
    """Normalize [distance_cm, left_tps, right_tps] into (1, 3) float32 array."""
    vec = np.array(
        [
            [
                max(0.0, min(1.0, float(distance_cm) / 400.0)),
                max(0.0, min(1.5, float(left_tps) / 60.0)),
                max(0.0, min(1.5, float(right_tps) / 60.0)),
            ]
        ],
        dtype=np.float32,
    )
    return vec


class BehavioralCloningPolicy(BaseNavigationPolicy):
    """Live inference adapter for Phase 2 TorchScript/ONNX Behavioral Cloning models."""

    def __init__(
        self,
        state: RoverState | None = None,
        weights_path: str | Path | None = None,
        device: str = "cpu",
        image_size: int = 224,
        emergency_stop_cm: float = 15.0,
        min_drive_speed: int = 35,
    ) -> None:
        self._state = state
        self._device_name = device
        self._image_size = image_size
        self._emergency_stop_cm = emergency_stop_cm
        self._min_drive_speed = min_drive_speed

        self._lock = threading.RLock()
        self._backend: str | None = None  # "torchscript" | "onnx"
        self._ts_model: Any | None = None
        self._ort_session: Any | None = None
        self._torch_device: Any | None = None

        self.loaded_weights_path: str | None = None
        self.last_terrain: str = "smooth"
        self.last_latency_ms: float = 0.0

        if weights_path is not None:
            resolved = resolve_weights_path(str(weights_path))
            if resolved.exists():
                self.reload_weights(resolved)

    @property
    def is_loaded(self) -> bool:
        with self._lock:
            return self._ts_model is not None or self._ort_session is not None

    def _select_torch_device(self, torch_mod: Any) -> Any:
        if self._device_name != "auto":
            return torch_mod.device(self._device_name)
        if torch_mod.cuda.is_available():
            return torch_mod.device("cuda")
        if hasattr(torch_mod.backends, "mps") and torch_mod.backends.mps.is_available():
            return torch_mod.device("mps")
        return torch_mod.device("cpu")

    def reload_weights(self, weights_path: str | Path) -> bool:
        """Hot-swap the active CNN_BC checkpoint (TorchScript .ts.pt/.pt or ONNX .onnx)."""
        path = Path(weights_path)
        if not path.exists():
            logger.warning("CNN_BC weights file not found: %s", path)
            return False

        suffix = path.suffix.lower()
        if suffix == ".onnx":
            try:
                import onnxruntime as ort
            except ImportError:
                logger.error("onnxruntime is not installed; cannot load %s", path)
                return False
            session = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
            with self._lock:
                self._backend = "onnx"
                self._ort_session = session
                self._ts_model = None
                self.loaded_weights_path = str(path)
            logger.info("Hot-swapped CNN_BC ONNX model: %s", path)
            return True

        # Default: TorchScript (.ts.pt or .pt)
        import torch

        device = self._select_torch_device(torch)
        model = torch.jit.load(str(path), map_location=device)
        model.eval()
        with self._lock:
            self._backend = "torchscript"
            self._ts_model = model
            self._ort_session = None
            self._torch_device = device
            self.loaded_weights_path = str(path)
        logger.info("Hot-swapped CNN_BC TorchScript model: %s (%s)", path, device)
        return True

    async def load_active_from_db(
        self, session_factory: async_sessionmaker[AsyncSession]
    ) -> bool:
        """Load the currently active CNN_BC model registered in PostgreSQL ai_models."""
        from app.db.models import AIModel

        try:
            async with session_factory() as db_session:
                stmt = (
                    select(AIModel)
                    .where(AIModel.phase == "CNN_BC", AIModel.is_active.is_(True))
                    .limit(1)
                )
                row = (await db_session.execute(stmt)).scalar_one_or_none()
                if row is None:
                    return False
                resolved = resolve_weights_path(row.weights_path)
                if not resolved.exists():
                    return False
                return self.reload_weights(resolved)
        except Exception as exc:
            logger.warning("Could not load active CNN_BC model from DB: %s", exc)
            return False

    def reset(self) -> None:
        self.last_terrain = "smooth"

    def _run_inference(
        self, img_nchw: np.ndarray, tel_vec: np.ndarray
    ) -> tuple[np.ndarray, float, np.ndarray]:
        with self._lock:
            backend = self._backend
            ts_model = self._ts_model
            ort_session = self._ort_session
            torch_device = self._torch_device

        if backend == "onnx" and ort_session is not None:
            outputs = ort_session.run(
                None,
                {"image": img_nchw, "telemetry": tel_vec},
            )
            action_logits = np.asarray(outputs[0])[0]
            speed_pred = float(np.asarray(outputs[1]).reshape(-1)[0])
            terrain_logits = np.asarray(outputs[2])[0]
            return action_logits, speed_pred, terrain_logits

        if backend == "torchscript" and ts_model is not None:
            import torch

            with torch.no_grad():
                img_t = torch.from_numpy(img_nchw).to(torch_device)
                tel_t = torch.from_numpy(tel_vec).to(torch_device)
                act_t, spd_t, ter_t = ts_model(img_t, tel_t)
                action_logits = act_t.detach().cpu().numpy()[0]
                speed_pred = float(spd_t.detach().cpu().reshape(-1)[0].item())
                terrain_logits = ter_t.detach().cpu().numpy()[0]
            return action_logits, speed_pred, terrain_logits

        raise RuntimeError("No CNN_BC model loaded")

    def compute_action(self, obs: Observation) -> ControlAction:
        if not self.is_loaded or obs.frame_bgr is None:
            return ControlAction(direction="stop", speed=0)

        t0 = time.perf_counter()
        img_nchw = preprocess_frame_bgr(obs.frame_bgr, image_size=self._image_size)
        tel_vec = preprocess_telemetry(obs.distance_cm, obs.left_tps, obs.right_tps)

        try:
            action_logits, speed_pred, terrain_logits = self._run_inference(img_nchw, tel_vec)
        except Exception as exc:
            logger.exception("CNN_BC inference failed: %s", exc)
            return ControlAction(direction="stop", speed=0)

        self.last_latency_ms = (time.perf_counter() - t0) * 1000.0

        action_idx = int(np.argmax(action_logits)) % len(DIRECTIONS)
        direction = DIRECTIONS[action_idx]

        terrain_idx = int(np.argmax(terrain_logits)) % len(TERRAIN_CLASSES)
        terrain_type = TERRAIN_CLASSES[terrain_idx]
        self.last_terrain = terrain_type

        # Keep HC-SR04 < 15 cm collision safety reflex active underneath
        if direction == "forward" and (
            obs.emergency_stop or (0.0 < obs.distance_cm < self._emergency_stop_cm)
        ):
            return ControlAction(direction="stop", speed=0)

        if direction == "stop":
            return ControlAction(direction="stop", speed=0)

        # Terrain-adaptive speed scaling
        raw_speed = max(0.0, min(1.0, speed_pred)) * 100.0
        scale = TERRAIN_SPEED_SCALE.get(terrain_type, 1.0)
        adapted_speed = round(raw_speed * scale)

        # Cap to runtime default_cruise_speed if state provides a tighter limit
        max_cap = 100
        if self._state is not None:
            params = self._state.get_runtime_params()
            if "default_cruise_speed" in params:
                max_cap = max(self._min_drive_speed, min(100, int(params["default_cruise_speed"])))

        final_speed = max(self._min_drive_speed, min(max_cap, adapted_speed))
        return ControlAction(direction=direction, speed=final_speed)
