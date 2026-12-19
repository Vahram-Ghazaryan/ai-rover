"""Stage 6 local dead-reckoning odometry and 2D occupancy grid mapper."""

from __future__ import annotations

import math
import threading
from collections import deque
from dataclasses import dataclass
from typing import Any

import numpy as np

CELL_UNKNOWN = -1
CELL_FREE = 0
CELL_OCCUPIED = 100


def wrap_angle(angle_rad: float) -> float:
    """Wrap angle into [-pi, pi]."""
    return (angle_rad + math.pi) % (2.0 * math.pi) - math.pi


@dataclass(slots=True)
class RoverPose:
    """Local 2D pose of the rover in meters and radians."""

    x: float = 0.0
    y: float = 0.0
    theta: float = 0.0


class OdometryMapper:
    """Estimates local pose from LM393 ticks and builds a 5 cm/cell 2D occupancy grid."""

    def __init__(
        self,
        cell_size_m: float = 0.05,
        grid_cells: int = 320,
        wheel_diameter_m: float = 0.065,
        slots_per_rev: int = 20,
        track_width_m: float = 0.155,
        turn_efficiency: float = 0.25,
        inflation_radius_m: float = 0.18,
    ) -> None:
        self.cell_size_m = cell_size_m
        self.grid_cells = grid_cells
        self.half_extent_m = (grid_cells * cell_size_m) / 2.0
        self.meters_per_tick = (math.pi * wheel_diameter_m) / slots_per_rev
        self.track_width_m = track_width_m
        self.turn_efficiency = turn_efficiency
        self.inflation_radius_m = inflation_radius_m

        self._lock = threading.RLock()
        self._pose = RoverPose()
        self._grid = np.full((grid_cells, grid_cells), CELL_UNKNOWN, dtype=np.int8)
        self._last_left_ticks: int | None = None
        self._last_right_ticks: int | None = None
        self._version: int = 0

        # Precompute circular inflation offsets
        r_cells = max(1, math.ceil(inflation_radius_m / cell_size_m))
        self._inflation_offsets: list[tuple[int, int]] = [
            (dx, dy)
            for dy in range(-r_cells, r_cells + 1)
            for dx in range(-r_cells, r_cells + 1)
            if dx * dx + dy * dy <= r_cells * r_cells
        ]

    def reset(self, x: float = 0.0, y: float = 0.0, theta: float = 0.0) -> None:
        """Reset pose, tick baselines, and occupancy grid."""
        with self._lock:
            self._pose = RoverPose(x=x, y=y, theta=wrap_angle(theta))
            self._grid.fill(CELL_UNKNOWN)
            self._last_left_ticks = None
            self._last_right_ticks = None
            self._version += 1

    @property
    def pose(self) -> RoverPose:
        with self._lock:
            return RoverPose(self._pose.x, self._pose.y, self._pose.theta)

    @property
    def version(self) -> int:
        with self._lock:
            return self._version

    def world_to_grid(self, x: float, y: float) -> tuple[int, int] | None:
        """Convert world (x, y) meters to (gx, gy) grid indices, or None if out of bounds."""
        gx = int(math.floor((x + self.half_extent_m) / self.cell_size_m))
        gy = int(math.floor((y + self.half_extent_m) / self.cell_size_m))
        if 0 <= gx < self.grid_cells and 0 <= gy < self.grid_cells:
            return gx, gy
        return None

    def grid_to_world(self, gx: int, gy: int) -> tuple[float, float]:
        """Convert (gx, gy) cell indices to cell-center world (x, y) meters."""
        x = (gx + 0.5) * self.cell_size_m - self.half_extent_m
        y = (gy + 0.5) * self.cell_size_m - self.half_extent_m
        return x, y

    @staticmethod
    def _infer_wheel_signs(
        cmd_direction: str,
        cmd_left_speed: int | None = None,
        cmd_right_speed: int | None = None,
    ) -> tuple[float, float]:
        if cmd_left_speed is not None and cmd_right_speed is not None:
            sl = 1.0 if cmd_left_speed > 0 else (-1.0 if cmd_left_speed < 0 else 0.0)
            sr = 1.0 if cmd_right_speed > 0 else (-1.0 if cmd_right_speed < 0 else 0.0)
            return sl, sr
        if cmd_direction == "backward":
            return -1.0, -1.0
        if cmd_direction == "left":
            return -1.0, 1.0
        if cmd_direction == "right":
            return 1.0, -1.0
        if cmd_direction == "forward":
            return 1.0, 1.0
        return 1.0, 1.0

    def update_odometry(
        self,
        left_ticks: int,
        right_ticks: int,
        cmd_direction: str = "forward",
        cmd_left_speed: int | None = None,
        cmd_right_speed: int | None = None,
    ) -> RoverPose:
        """Update dead-reckoning pose from cumulative LM393 encoder ticks."""
        with self._lock:
            if self._last_left_ticks is None or self._last_right_ticks is None:
                self._last_left_ticks = left_ticks
                self._last_right_ticks = right_ticks
                cell = self.world_to_grid(self._pose.x, self._pose.y)
                if cell is not None:
                    self._grid[cell[1], cell[0]] = CELL_FREE
                return RoverPose(self._pose.x, self._pose.y, self._pose.theta)

            d_left_ticks = max(0, left_ticks - self._last_left_ticks)
            d_right_ticks = max(0, right_ticks - self._last_right_ticks)
            self._last_left_ticks = left_ticks
            self._last_right_ticks = right_ticks

            if d_left_ticks == 0 and d_right_ticks == 0:
                return RoverPose(self._pose.x, self._pose.y, self._pose.theta)

            sign_l, sign_r = self._infer_wheel_signs(
                cmd_direction, cmd_left_speed, cmd_right_speed
            )
            dl = sign_l * d_left_ticks * self.meters_per_tick
            dr = sign_r * d_right_ticks * self.meters_per_tick

            d_center = 0.5 * (dl + dr)
            d_theta = ((dr - dl) / self.track_width_m) * self.turn_efficiency

            new_theta = wrap_angle(self._pose.theta + d_theta)
            new_x = self._pose.x + d_center * math.cos(new_theta)
            new_y = self._pose.y + d_center * math.sin(new_theta)

            self._pose = RoverPose(x=new_x, y=new_y, theta=new_theta)
            cell = self.world_to_grid(new_x, new_y)
            if cell is not None:
                self._grid[cell[1], cell[0]] = CELL_FREE
            return RoverPose(self._pose.x, self._pose.y, self._pose.theta)

    def _bresenham(self, x0: int, y0: int, x1: int, y1: int) -> list[tuple[int, int]]:
        """Return grid cells along a line from (x0, y0) to (x1, y1)."""
        cells: list[tuple[int, int]] = []
        dx = abs(x1 - x0)
        dy = abs(y1 - y0)
        sx = 1 if x0 < x1 else -1
        sy = 1 if y0 < y1 else -1
        err = dx - dy
        cx, cy = x0, y0
        while True:
            cells.append((cx, cy))
            if cx == x1 and cy == y1:
                break
            e2 = 2 * err
            if e2 > -dy:
                err -= dy
                cx += sx
            if e2 < dx:
                err += dx
                cy += sy
        return cells

    def update_from_ultrasonic(
        self,
        distance_cm: float,
        max_range_m: float = 3.8,
        sensor_offset_m: float = 0.12,
    ) -> None:
        """Raycast HC-SR04 reading along current heading and update occupancy grid."""
        if distance_cm <= 0.0:
            return
        dist_m = distance_cm / 100.0
        with self._lock:
            ray_len = min(dist_m, max_range_m) + sensor_offset_m
            end_x = self._pose.x + ray_len * math.cos(self._pose.theta)
            end_y = self._pose.y + ray_len * math.sin(self._pose.theta)

            start_cell = self.world_to_grid(self._pose.x, self._pose.y)
            if start_cell is None:
                return
            end_cell = self.world_to_grid(end_x, end_y)
            hit_out_of_bounds = end_cell is None
            if end_cell is None:
                # Clamp endpoint to grid bounds so free space along the ray is still recorded
                clamped_x = max(
                    -self.half_extent_m + 1e-4,
                    min(self.half_extent_m - 1e-4, end_x),
                )
                clamped_y = max(
                    -self.half_extent_m + 1e-4,
                    min(self.half_extent_m - 1e-4, end_y),
                )
                end_cell = self.world_to_grid(clamped_x, clamped_y)
                if end_cell is None:
                    return

            line = self._bresenham(start_cell[0], start_cell[1], end_cell[0], end_cell[1])
            for gx, gy in line[:-1]:
                if 0 <= gx < self.grid_cells and 0 <= gy < self.grid_cells:
                    self._grid[gy, gx] = CELL_FREE

            if dist_m < max_range_m and not hit_out_of_bounds:
                ex, ey = line[-1]
                if 0 <= ex < self.grid_cells and 0 <= ey < self.grid_cells:
                    if self._grid[ey, ex] != CELL_OCCUPIED:
                        self._version += 1
                    self._grid[ey, ex] = CELL_OCCUPIED
            else:
                ex, ey = line[-1]
                if 0 <= ex < self.grid_cells and 0 <= ey < self.grid_cells:
                    self._grid[ey, ex] = CELL_FREE

    def update_from_detections(
        self,
        detections: list[dict[str, Any]],
        frame_width: int = 320,
        frame_height: int = 240,
        hfov_deg: float = 62.0,
        min_conf: float = 0.45,
    ) -> None:
        """Project YOLOv8 visual obstacle detections into the 2D occupancy grid."""
        if not detections or frame_width <= 0 or frame_height <= 0:
            return
        hfov_rad = math.radians(hfov_deg)
        with self._lock:
            for det in detections:
                conf = float(det.get("confidence", det.get("conf", 0.0)))
                if conf < min_conf:
                    continue
                label = str(det.get("label", det.get("class", ""))).lower()
                if "beacon" in label:
                    continue
                bbox = det.get("bbox") or det.get("bbox_xyxy")
                if not bbox or len(bbox) != 4:
                    continue
                x1, _y1, x2, y2 = (float(v) for v in bbox)
                cx = 0.5 * (x1 + x2)
                # Horizontal offset: left of center -> positive bearing (CCW)
                norm_x = (0.5 * frame_width - cx) / (0.5 * frame_width)
                bearing = norm_x * (0.5 * hfov_rad)
                # Approximate ground-plane range from bottom edge y2/H in [0.35m .. 3.0m]
                closeness = max(0.05, min(1.0, y2 / float(frame_height)))
                est_range_m = max(0.30, min(3.0, 0.30 + (1.0 - closeness) * 2.5))

                obs_angle = self._pose.theta + bearing
                ox = self._pose.x + est_range_m * math.cos(obs_angle)
                oy = self._pose.y + est_range_m * math.sin(obs_angle)
                cell = self.world_to_grid(ox, oy)
                if cell is not None:
                    gx, gy = cell
                    if self._grid[gy, gx] != CELL_OCCUPIED:
                        self._version += 1
                    self._grid[gy, gx] = CELL_OCCUPIED

    def mark_obstacle_world(self, x: float, y: float) -> None:
        """Manually mark a world coordinate (x, y) as occupied (useful for tests)."""
        with self._lock:
            cell = self.world_to_grid(x, y)
            if cell is not None:
                gx, gy = cell
                if self._grid[gy, gx] != CELL_OCCUPIED:
                    self._version += 1
                self._grid[gy, gx] = CELL_OCCUPIED

    def get_clearer_direction(self, max_range_m: float = 2.5) -> tuple[str, float, float]:
        """Compare free-space clearance on left (+20..+90 deg) vs right (-20..-90 deg)."""
        with self._lock:
            px, py, ptheta = self._pose.x, self._pose.y, self._pose.theta

            def _fan_clearance(angles_deg: tuple[int, ...]) -> float:
                total = 0.0
                for deg in angles_deg:
                    ang = ptheta + math.radians(deg)
                    ca, sa = math.cos(ang), math.sin(ang)
                    clear = max_range_m
                    d = 0.15
                    while d <= max_range_m:
                        cell = self.world_to_grid(px + d * ca, py + d * sa)
                        if cell is None:
                            clear = d
                            break
                        if self._grid[cell[1], cell[0]] == CELL_OCCUPIED:
                            clear = d
                            break
                        d += 0.10
                    total += clear
                return total / len(angles_deg)

            left_clear = _fan_clearance((20, 35, 50, 65, 80))
            right_clear = _fan_clearance((-20, -35, -50, -65, -80))
            chosen = "left" if left_clear >= right_clear else "right"
            return chosen, left_clear, right_clear

    def find_bfs_frontier_target(
        self,
        min_dist_m: float = 0.80,
        max_dist_m: float = 4.50,
    ) -> tuple[float, float] | None:
        """Find nearest reachable unexplored (CELL_UNKNOWN) frontier using BFS."""
        inflated = self.get_inflated_grid()
        with self._lock:
            start = self.world_to_grid(self._pose.x, self._pose.y)
            if start is None:
                return None
            sx, sy = start
            min_cells_sq = (min_dist_m / self.cell_size_m) ** 2
            max_cells_sq = (max_dist_m / self.cell_size_m) ** 2

            # Stride 2 cells (~10 cm) for fast BFS frontier discovery
            step = 2
            queue: deque[tuple[int, int]] = deque([(sx, sy)])
            visited: set[tuple[int, int]] = {(sx, sy)}

            while queue:
                cx, cy = queue.popleft()
                dx_s = cx - sx
                dy_s = cy - sy
                d2 = dx_s * dx_s + dy_s * dy_s

                if d2 >= min_cells_sq and self._grid[cy, cx] == CELL_UNKNOWN and not inflated[cy, cx]:
                    # Ensure surrounding 5x5 neighborhood is mostly unexplored & obstacle-free
                    unk_count = 0
                    occ_near = False
                    for ny in range(max(0, cy - 2), min(self.grid_cells, cy + 3)):
                        for nx in range(max(0, cx - 2), min(self.grid_cells, cx + 3)):
                            if inflated[ny, nx]:
                                occ_near = True
                                break
                            if self._grid[ny, nx] == CELL_UNKNOWN:
                                unk_count += 1
                        if occ_near:
                            break
                    if not occ_near and unk_count >= 18:
                        return self.grid_to_world(cx, cy)

                if d2 >= max_cells_sq:
                    continue

                for ddx, ddy in ((step, 0), (-step, 0), (0, step), (0, -step)):
                    nx, ny = cx + ddx, cy + ddy
                    if not (0 <= nx < self.grid_cells and 0 <= ny < self.grid_cells):
                        continue
                    if (nx, ny) in visited:
                        continue
                    if inflated[ny, nx]:
                        continue
                    visited.add((nx, ny))
                    queue.append((nx, ny))

            return None

    def get_inflated_grid(self) -> np.ndarray:
        """Return a boolean (H, W) grid where True indicates an occupied/inflated cell."""
        with self._lock:
            occupied_ys, occupied_xs = np.where(self._grid == CELL_OCCUPIED)
            inflated = np.zeros((self.grid_cells, self.grid_cells), dtype=bool)
            for oy, ox in zip(occupied_ys.tolist(), occupied_xs.tolist(), strict=False):
                for dx, dy in self._inflation_offsets:
                    nx, ny = ox + dx, oy + dy
                    if 0 <= nx < self.grid_cells and 0 <= ny < self.grid_cells:
                        inflated[ny, nx] = True
            return inflated

    def get_grid_copy(self) -> np.ndarray:
        """Return a copy of the raw int8 occupancy grid."""
        with self._lock:
            return self._grid.copy()

    def to_map_snapshot(
        self,
        goal: tuple[float, float] | None = None,
        path: list[tuple[float, float]] | None = None,
        algorithm: str = "astar",
        goal_reached: bool = False,
    ) -> dict[str, Any]:
        """Build a compact JSON-serializable map snapshot for the Cockpit MiniMapOverlay."""
        with self._lock:
            occ_ys, occ_xs = np.where(self._grid == CELL_OCCUPIED)
            free_ys, free_xs = np.where(self._grid == CELL_FREE)
            # Downsample free cells slightly if very dense to keep WS payload small
            free_pairs = [
                [int(gx), int(gy)]
                for gx, gy in zip(free_xs.tolist()[::2], free_ys.tolist()[::2], strict=False)
            ]
            occ_pairs = [
                [int(gx), int(gy)]
                for gx, gy in zip(occ_xs.tolist(), occ_ys.tolist(), strict=False)
            ]
            return {
                "grid_cells": self.grid_cells,
                "cell_size_m": self.cell_size_m,
                "half_extent_m": self.half_extent_m,
                "pose": {
                    "x": round(self._pose.x, 3),
                    "y": round(self._pose.y, 3),
                    "theta": round(self._pose.theta, 4),
                },
                "occupied_cells": occ_pairs,
                "free_cells": free_pairs,
                "goal": {"x": round(goal[0], 3), "y": round(goal[1], 3)} if goal else None,
                "path": [[round(px, 3), round(py, 3)] for px, py in (path or [])],
                "algorithm": algorithm,
                "goal_reached": goal_reached,
            }
