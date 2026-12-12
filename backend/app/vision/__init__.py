"""AI Vision package for YOLOv8 object detection and HUD annotation."""

from app.vision.detector import VisionWorker, map_obstacle_category, select_device

__all__ = ["VisionWorker", "map_obstacle_category", "select_device"]
