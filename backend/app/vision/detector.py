"""Async YOLOv8 VisionWorker with thread-safe weight hot-swapping and HUD annotation."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from app.core.config import BACKEND_DIR
from app.core.state import RoverState, RoverTelemetry

logger = logging.getLogger(__name__)

# Mapping from COCO / custom detector labels to FRD §6 Step 3 obstacle semantics.
_PERSON_LABELS = frozenset({"person"})
_PLANT_LABELS = frozenset({"potted plant", "potted_plant", "tree", "plant"})
_WALL_LABELS = frozenset({"wall", "door"})
_ROCK_OBSTACLE_LABELS = frozenset(
    {
        "rock",
        "chair",
        "bench",
        "couch",
        "bed",
        "dining table",
        "toilet",
        "tv",
        "suitcase",
        "backpack",
        "handbag",
        "bottle",
        "cup",
        "bowl",
        "box",
        "crate",
        "obstacle",
        "barrel",
        "traffic light",
        "fire hydrant",
        "stop sign",
        "parking meter",
        "bicycle",
        "motorcycle",
        "car",
        "bus",
        "truck",
    }
)

_CATEGORY_COLORS_BGR: dict[str, tuple[int, int, int]] = {
    "Person": (68, 68, 239),         # Rose/Red
    "Tree/Plant": (129, 185, 16),    # Emerald
    "Wall/Door": (11, 158, 245),     # Amber
    "Rock/Obstacle": (246, 130, 59), # Blue
    "Other": (234, 179, 8),          # Cyan/Teal
}


def select_device(preferred: str = "auto") -> str:
    """Select compute device in priority order: cuda -> mps -> cpu."""
    pref = preferred.strip().lower()
    if pref and pref != "auto":
        return pref
    try:
        import torch

        if torch.cuda.is_available():
            return "cuda"
        if getattr(torch.backends, "mps", None) is not None and torch.backends.mps.is_available():
            return "mps"
    except Exception:
        pass
    return "cpu"


def map_obstacle_category(raw_class: str) -> str:
    """Map raw detector class label to FRD §6 Step 3 rover obstacle category."""
    normalized = raw_class.strip().lower().replace("_", " ")
    if normalized in _PERSON_LABELS:
        return "Person"
    if normalized in _PLANT_LABELS or raw_class.strip().lower() in _PLANT_LABELS:
        return "Tree/Plant"
    if normalized in _WALL_LABELS:
        return "Wall/Door"
    if normalized in _ROCK_OBSTACLE_LABELS:
        return "Rock/Obstacle"
    return "Other"


def resolve_weights_path(weights_path: str | Path) -> Path:
    """Resolve weights path against CWD, backend/, or monorepo root directory."""
    candidate = Path(weights_path)
    if candidate.is_absolute() or candidate.exists():
        return candidate
    backend_relative = (BACKEND_DIR / candidate).resolve()
    if backend_relative.exists():
        return backend_relative
    repo_relative = (BACKEND_DIR.parent / candidate).resolve()
    if repo_relative.exists():
        return repo_relative
    return backend_relative


def _draw_dashed_vline(
    img: np.ndarray,
    x: int,
    color: tuple[int, int, int],
    thickness: int = 1,
    dash_len: int = 8,
    gap_len: int = 6,
) -> None:
    h = img.shape[0]
    y = 0
    while y < h:
        y_end = min(y + dash_len, h)
        cv2.line(img, (x, y), (x, y_end), color, thickness, cv2.LINE_AA)
        y += dash_len + gap_len


def _draw_nav_arrow(
    img: np.ndarray,
    direction: str,
    speed: int,
    emergency_stop: bool,
) -> None:
    h, w = img.shape[:2]
    cx, cy = w // 2, h - 26
    if emergency_stop or direction == "stop":
        cv2.circle(img, (cx, cy), 12, (68, 68, 239), 2, cv2.LINE_AA)
        cv2.putText(
            img,
            "STOP",
            (cx - 18, cy + 20),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.38,
            (120, 120, 255),
            1,
            cv2.LINE_AA,
        )
        return

    color = (129, 185, 16)
    tip = (cx, cy - 16)
    tail = (cx, cy + 10)
    if direction == "backward":
        tip, tail = (cx, cy + 16), (cx, cy - 10)
        color = (11, 158, 245)
    elif direction == "left":
        tip, tail = (cx - 18, cy), (cx + 12, cy)
        color = (248, 189, 56)
    elif direction == "right":
        tip, tail = (cx + 18, cy), (cx - 12, cy)
        color = (248, 189, 56)

    cv2.arrowedLine(img, tail, tip, color, 2, cv2.LINE_AA, tipLength=0.45)
    cv2.putText(
        img,
        f"{direction.upper()} {speed}%",
        (cx + 24, cy + 4),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.38,
        color,
        1,
        cv2.LINE_AA,
    )


def annotate_frame(
    frame_bgr: np.ndarray,
    detections: list[dict[str, Any]],
    telemetry: RoverTelemetry,
    last_cmd: dict[str, Any],
    inference_fps: float,
) -> np.ndarray:
    """Render bounding boxes, 3-corridor dividers, ultrasonic HUD, and nav arrow."""
    annotated = frame_bgr.copy()
    h, w = annotated.shape[:2]

    # 1. Three navigation corridor dividers (0.33W, 0.67W)
    left_x = int(round(0.33 * w))
    right_x = int(round(0.67 * w))
    divider_color = (232, 165, 56)
    _draw_dashed_vline(annotated, left_x, divider_color, thickness=1)
    _draw_dashed_vline(annotated, right_x, divider_color, thickness=1)

    # 2. Bounding boxes and semantic + confidence labels
    for det in detections:
        x1, y1, x2, y2 = (int(round(v)) for v in det["bbox_xyxy"])
        x1 = max(0, min(w - 1, x1))
        x2 = max(0, min(w - 1, x2))
        y1 = max(0, min(h - 1, y1))
        y2 = max(0, min(h - 1, y2))

        category = str(det.get("class", "Other"))
        raw_class = str(det.get("raw_class", category))
        conf = float(det.get("conf", 0.0))
        color = _CATEGORY_COLORS_BGR.get(category, (234, 179, 8))

        cv2.rectangle(annotated, (x1, y1), (x2, y2), color, 2)
        label = (
            f"{category} {conf:.2f}"
            if raw_class.lower() == category.lower()
            else f"{category}:{raw_class} {conf:.2f}"
        )
        (tw, th), baseline = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.40, 1)
        label_y = max(th + 4, y1)
        cv2.rectangle(
            annotated,
            (x1, label_y - th - 4),
            (min(w - 1, x1 + tw + 6), label_y + baseline - 2),
            color,
            -1,
        )
        cv2.putText(
            annotated,
            label,
            (x1 + 3, label_y - 3),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.40,
            (15, 23, 42),
            1,
            cv2.LINE_AA,
        )

    # 3. Top-left HUD: Inference FPS + HC-SR04 Distance
    dist = telemetry.distance_cm
    if dist >= 40.0:
        dist_color = (129, 185, 16)
    elif dist >= 20.0:
        dist_color = (11, 158, 245)
    else:
        dist_color = (68, 68, 239)
    cv2.rectangle(annotated, (6, 6), (170, 44), (15, 23, 42), -1)
    cv2.putText(
        annotated,
        f"YOLO: {inference_fps:4.1f} FPS",
        (12, 21),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.42,
        (226, 232, 240),
        1,
        cv2.LINE_AA,
    )
    hud_dist = f"DIST: {dist:5.1f} cm" + (" [E-STOP]" if telemetry.emergency_stop else "")
    cv2.putText(
        annotated,
        hud_dist,
        (12, 38),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.42,
        dist_color,
        1,
        cv2.LINE_AA,
    )

    # 4. Bottom-center active navigation decision arrow
    _draw_nav_arrow(
        annotated,
        direction=str(last_cmd.get("direction", "stop")),
        speed=int(last_cmd.get("speed", 0)),
        emergency_stop=telemetry.emergency_stop,
    )
    return annotated


class VisionWorker:
    """Runs Ultralytics YOLOv8 inference off the event loop and publishes HUD overlays."""

    def __init__(
        self,
        state: RoverState,
        weights_path: str | Path = "../ml/weights/yolov8n.pt",
        confidence_threshold: float = 0.45,
        imgsz: int = 320,
        device: str = "auto",
        jpeg_quality: int = 80,
        model: Any | None = None,
    ) -> None:
        self.state = state
        self.weights_path = resolve_weights_path(weights_path)
        self.confidence_threshold = confidence_threshold
        self.imgsz = imgsz
        self.device = select_device(device)
        self.jpeg_quality = jpeg_quality

        self._model_lock = threading.RLock()
        self._model: Any | None = model
        self._running = False
        self._task: asyncio.Task[None] | None = None
        self._last_frame_ts: float = -1.0
        self._infer_times: deque[float] = deque(maxlen=30)

    def _ensure_model_loaded(self) -> Any:
        with self._model_lock:
            if self._model is None:
                from ultralytics import YOLO

                self.weights_path.parent.mkdir(parents=True, exist_ok=True)
                logger.info(
                    "Loading YOLOv8 weights from %s on device=%s",
                    self.weights_path,
                    self.device,
                )
                self._model = YOLO(str(self.weights_path))
            return self._model

    def reload_weights(self, weights_path: str | Path) -> None:
        """Thread-safely hot-swap active YOLOv8 weights at runtime."""
        resolved = resolve_weights_path(weights_path)
        from ultralytics import YOLO

        new_model = YOLO(str(resolved))
        with self._model_lock:
            self.weights_path = resolved
            self._model = new_model
        logger.info("Hot-swapped YOLOv8 weights to %s", resolved)

    def start(self) -> None:
        """Start the background async VisionWorker task."""
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._run_loop(), name="vision_worker")

    async def stop(self) -> None:
        """Stop the background VisionWorker task."""
        self._running = False
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    def _compute_fps(self, now: float) -> float:
        self._infer_times.append(now)
        if len(self._infer_times) < 2:
            return 0.0
        elapsed = self._infer_times[-1] - self._infer_times[0]
        if elapsed <= 0:
            return 0.0
        return (len(self._infer_times) - 1) / elapsed

    def _parse_results(self, results: Any) -> list[dict[str, Any]]:
        detections: list[dict[str, Any]] = []
        if not results:
            return detections
        res = results[0]
        boxes = getattr(res, "boxes", None)
        names = getattr(res, "names", {}) or {}
        if boxes is None or len(boxes) == 0:
            return detections

        xyxy_list = boxes.xyxy.tolist()
        conf_list = boxes.conf.tolist()
        cls_list = boxes.cls.tolist()
        for xyxy, conf, cls_id in zip(xyxy_list, conf_list, cls_list, strict=False):
            cls_idx = int(cls_id)
            if isinstance(names, dict):
                raw_class = str(names.get(cls_idx, cls_idx))
            elif isinstance(names, (list, tuple)) and 0 <= cls_idx < len(names):
                raw_class = str(names[cls_idx])
            else:
                raw_class = str(cls_idx)
            detections.append(
                {
                    "class": map_obstacle_category(raw_class),
                    "raw_class": raw_class,
                    "conf": round(float(conf), 3),
                    "bbox_xyxy": [round(float(v), 1) for v in xyxy[:4]],
                }
            )
        return detections

    def process_frame_sync(
        self, frame_bgr: np.ndarray, conf: float | None = None
    ) -> list[dict[str, Any]]:
        """Run synchronous inference + annotation on one frame and update RoverState."""
        conf_thresh = conf if conf is not None else self.confidence_threshold
        with self._model_lock:
            model = self._ensure_model_loaded()
            results = model.predict(
                source=frame_bgr,
                imgsz=self.imgsz,
                conf=conf_thresh,
                device=self.device,
                verbose=False,
            )

        detections = self._parse_results(results)
        fps = self._compute_fps(time.monotonic())
        telemetry = self.state.get_telemetry()
        last_cmd = self.state.get_last_command()
        annotated = annotate_frame(
            frame_bgr=frame_bgr,
            detections=detections,
            telemetry=telemetry,
            last_cmd=last_cmd,
            inference_fps=fps,
        )
        ok, buf = cv2.imencode(
            ".jpg",
            annotated,
            [cv2.IMWRITE_JPEG_QUALITY, self.jpeg_quality],
        )
        annotated_jpeg = buf.tobytes() if ok else None
        self.state.update_vision_result(
            detections=detections,
            annotated_frame=annotated,
            annotated_jpeg=annotated_jpeg,
            inference_fps=fps,
        )
        return detections

    async def step_once(self) -> bool:
        """Process the latest raw frame once if a new frame has arrived."""
        frame_bgr, frame_ts = self.state.get_raw_frame()
        if frame_bgr is None or frame_ts <= self._last_frame_ts:
            return False

        self._last_frame_ts = frame_ts
        runtime_params = self.state.get_runtime_params()
        conf = float(runtime_params.get("yolo_conf", self.confidence_threshold))
        await asyncio.to_thread(self.process_frame_sync, frame_bgr, conf)
        return True

    async def _run_loop(self) -> None:
        while self._running:
            try:
                processed = await self.step_once()
                if not processed:
                    await asyncio.sleep(0.005)
                else:
                    await asyncio.sleep(0)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.exception("Error in VisionWorker loop: %s", exc)
                await asyncio.sleep(0.1)
