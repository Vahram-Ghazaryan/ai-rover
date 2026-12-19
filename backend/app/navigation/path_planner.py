"""Stage 6 A* and Dijkstra grid path planner and GoalNavigationPolicy."""

from __future__ import annotations

import heapq
import math
import time
from collections.abc import Callable
from typing import Literal

import numpy as np

from app.navigation.base import BaseNavigationPolicy, ControlAction, Observation
from app.navigation.odometry_mapper import OdometryMapper, wrap_angle

PlannerAlgorithm = Literal["astar", "dijkstra"]

_SQRT2 = math.sqrt(2.0)
_NEIGHBORS_8: tuple[tuple[int, int, float], ...] = (
    (1, 0, 1.0),
    (-1, 0, 1.0),
    (0, 1, 1.0),
    (0, -1, 1.0),
    (1, 1, _SQRT2),
    (1, -1, _SQRT2),
    (-1, 1, _SQRT2),
    (-1, -1, _SQRT2),
)


def _heuristic(a: tuple[int, int], b: tuple[int, int], algorithm: str) -> float:
    if algorithm == "dijkstra":
        return 0.0
    dx = abs(a[0] - b[0])
    dy = abs(a[1] - b[1])
    # Octile distance (admissible & consistent for 8-connected grid)
    return (dx + dy) + (_SQRT2 - 2.0) * min(dx, dy)


def _nearest_free_cell(
    grid: np.ndarray, cell: tuple[int, int], max_radius: int = 8
) -> tuple[int, int] | None:
    h, w = grid.shape
    cx, cy = cell
    if 0 <= cx < w and 0 <= cy < h and not grid[cy, cx]:
        return cell
    for r in range(1, max_radius + 1):
        best: tuple[int, int] | None = None
        best_d2 = float("inf")
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                nx, ny = cx + dx, cy + dy
                if 0 <= nx < w and 0 <= ny < h and not grid[ny, nx]:
                    d2 = dx * dx + dy * dy
                    if d2 < best_d2:
                        best_d2 = d2
                        best = (nx, ny)
        if best is not None:
            return best
    return None


def plan_grid_path(
    inflated_grid: np.ndarray,
    start: tuple[int, int],
    goal: tuple[int, int],
    algorithm: PlannerAlgorithm = "astar",
) -> list[tuple[int, int]]:
    """Compute shortest collision-free 8-connected path using A* or Dijkstra."""
    h, w = inflated_grid.shape
    sx, sy = start
    gx, gy = goal
    if not (0 <= sx < w and 0 <= sy < h and 0 <= gx < w and 0 <= gy < h):
        return []

    # Ensure start cell is traversable even if rover is grazing an inflated wall
    work_grid = inflated_grid
    if work_grid[sy, sx]:
        work_grid = inflated_grid.copy()
        work_grid[sy, sx] = False

    resolved_goal = _nearest_free_cell(work_grid, (gx, gy))
    if resolved_goal is None:
        return []
    gx, gy = resolved_goal

    if (sx, sy) == (gx, gy):
        return [(sx, sy)]

    open_heap: list[tuple[float, float, int, int]] = []
    g_score: dict[tuple[int, int], float] = {(sx, sy): 0.0}
    came_from: dict[tuple[int, int], tuple[int, int]] = {}
    closed: set[tuple[int, int]] = set()

    h0 = _heuristic((sx, sy), (gx, gy), algorithm)
    heapq.heappush(open_heap, (h0, 0.0, sx, sy))

    while open_heap:
        _f, g, cx, cy = heapq.heappop(open_heap)
        curr = (cx, cy)
        if curr in closed:
            continue
        if curr == (gx, gy):
            path = [curr]
            while curr in came_from:
                curr = came_from[curr]
                path.append(curr)
            path.reverse()
            return path
        closed.add(curr)

        for dx, dy, step_cost in _NEIGHBORS_8:
            nx, ny = cx + dx, cy + dy
            if not (0 <= nx < w and 0 <= ny < h):
                continue
            if work_grid[ny, nx]:
                continue
            # Prevent diagonal corner-cutting across occupied cells
            if dx != 0 and dy != 0 and (work_grid[cy, nx] or work_grid[ny, cx]):
                continue
            nxt = (nx, ny)
            if nxt in closed:
                continue
            tentative_g = g + step_cost
            if tentative_g < g_score.get(nxt, float("inf")):
                g_score[nxt] = tentative_g
                came_from[nxt] = curr
                f_val = tentative_g + _heuristic(nxt, (gx, gy), algorithm)
                heapq.heappush(open_heap, (f_val, tentative_g, nx, ny))

    return []


def simplify_path(
    world_path: list[tuple[float, float]], min_spacing_m: float = 0.12
) -> list[tuple[float, float]]:
    """Downsample dense grid cells into spaced waypoints while keeping start & goal."""
    if len(world_path) <= 2:
        return list(world_path)
    simplified = [world_path[0]]
    for pt in world_path[1:-1]:
        lx, ly = simplified[-1]
        if math.hypot(pt[0] - lx, pt[1] - ly) >= min_spacing_m:
            simplified.append(pt)
    simplified.append(world_path[-1])
    return simplified


class PathPlanner:
    """Manages goal state, dynamic obstacle replanning, and A*/Dijkstra selection."""

    def __init__(
        self,
        mapper: OdometryMapper,
        algorithm: PlannerAlgorithm = "astar",
    ) -> None:
        self.mapper = mapper
        self.algorithm: PlannerAlgorithm = algorithm
        self.goal: tuple[float, float] | None = None
        self.goal_reached: bool = False
        self.current_path: list[tuple[float, float]] = []
        self._last_grid_version: int = -1

    def set_algorithm(self, algorithm: str) -> None:
        algo = algorithm.lower()
        if algo not in ("astar", "dijkstra"):
            raise ValueError(f"Unsupported planner algorithm: {algorithm}")
        if algo != self.algorithm:
            self.algorithm = algo  # type: ignore[assignment]
            self._last_grid_version = -1

    def set_goal(
        self, x: float, y: float, algorithm: str | None = None
    ) -> list[tuple[float, float]]:
        if algorithm is not None:
            self.set_algorithm(algorithm)
        self.goal = (float(x), float(y))
        self.goal_reached = False
        self._last_grid_version = -1
        return self.plan(force=True)

    def clear_goal(self) -> None:
        self.goal = None
        self.goal_reached = False
        self.current_path = []

    def _path_is_blocked(self, inflated: np.ndarray) -> bool:
        if not self.current_path:
            return True
        for wx, wy in self.current_path:
            cell = self.mapper.world_to_grid(wx, wy)
            if cell is not None and inflated[cell[1], cell[0]]:
                return True
        return False

    def plan(self, force: bool = False) -> list[tuple[float, float]]:
        """Compute or dynamically replan path from current pose to goal."""
        if self.goal is None:
            self.current_path = []
            return []

        pose = self.mapper.pose
        start_cell = self.mapper.world_to_grid(pose.x, pose.y)
        goal_cell = self.mapper.world_to_grid(self.goal[0], self.goal[1])
        if start_cell is None or goal_cell is None:
            self.current_path = []
            return []

        inflated = self.mapper.get_inflated_grid()
        grid_ver = self.mapper.version
        if not force and self.current_path and grid_ver == self._last_grid_version:
            return self.current_path

        if force or self._last_grid_version != grid_ver or self._path_is_blocked(inflated):
            grid_path = plan_grid_path(
                inflated_grid=inflated,
                start=start_cell,
                goal=goal_cell,
                algorithm=self.algorithm,
            )
            self._last_grid_version = grid_ver
            if not grid_path:
                self.current_path = []
            else:
                world_pts = [self.mapper.grid_to_world(gx, gy) for gx, gy in grid_path]
                world_pts[-1] = self.goal
                self.current_path = simplify_path(world_pts)

        return self.current_path


class GoalNavigationPolicy(BaseNavigationPolicy):
    """Pure-pursuit waypoint follower with local ultrasonic collision avoidance."""

    def __init__(
        self,
        mapper: OdometryMapper,
        planner: PathPlanner,
        goal_tolerance_m: float = 0.15,
        lookahead_m: float = 0.30,
        cruise_speed: int = 55,
        turn_speed: int = 48,
        safe_stop_cm: float = 20.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.mapper = mapper
        self.planner = planner
        self.goal_tolerance_m = goal_tolerance_m
        self.lookahead_m = lookahead_m
        self.cruise_speed = cruise_speed
        self.turn_speed = turn_speed
        self.safe_stop_cm = safe_stop_cm
        self._clock = clock

        self._escape_phase: str = "NONE"
        self._escape_until: float = 0.0
        self._escape_dir: str = "left"
        self._last_action_dir: str = "stop"
        self._stall_since: float | None = None

    def reset(self) -> None:
        self._escape_phase = "NONE"
        self._escape_until = 0.0
        self._last_action_dir = "stop"
        self._stall_since = None

    def _pick_target_waypoint(
        self, x: float, y: float, path: list[tuple[float, float]]
    ) -> tuple[float, float]:
        for wx, wy in path:
            if math.hypot(wx - x, wy - y) >= self.lookahead_m:
                return wx, wy
        return path[-1]

    def compute_action(self, obs: Observation) -> ControlAction:
        goal = self.planner.goal
        if goal is None:
            return ControlAction(direction="stop", speed=0)

        pose = self.mapper.pose
        dist_to_goal = math.hypot(goal[0] - pose.x, goal[1] - pose.y)
        if dist_to_goal <= self.goal_tolerance_m:
            self.planner.goal_reached = True
            self.planner.current_path = []
            return ControlAction(direction="stop", speed=0)

        now = self._clock()

        # Continue any active escape maneuver to completion so rover clears the obstacle
        if self._escape_phase == "REVERSE":
            if now < self._escape_until:
                self._last_action_dir = "backward"
                return ControlAction(direction="backward", speed=45)
            self._escape_phase = "PIVOT"
            self._escape_until = now + 0.45
        if self._escape_phase == "PIVOT":
            if now < self._escape_until:
                self._last_action_dir = self._escape_dir
                return ControlAction(direction=self._escape_dir, speed=self.turn_speed)
            self._escape_phase = "NONE"
            self._stall_since = None
            self.planner.plan(force=True)

        # Detect encoder stall while commanding forward (e.g. side/corner clipping an obstacle)
        is_stalled = False
        if self._last_action_dir == "forward" and obs.left_tps < 1.0 and obs.right_tps < 1.0:
            if self._stall_since is None:
                self._stall_since = now
            elif (now - self._stall_since) >= 0.35:
                is_stalled = True
        else:
            self._stall_since = None

        # Local ultrasonic reflex OR side-collision stall triggers reverse -> pivot -> replan
        if obs.emergency_stop or (0.0 < obs.distance_cm < self.safe_stop_cm) or is_stalled:
            if is_stalled:
                # Mark the blocking spot just ahead so A*/Dijkstra routes around it
                bx = pose.x + 0.22 * math.cos(pose.theta)
                by = pose.y + 0.22 * math.sin(pose.theta)
                self.mapper.mark_obstacle_world(bx, by)
            self._escape_phase = "REVERSE"
            self._escape_until = now + 0.45
            self._escape_dir = "left" if self._escape_dir == "right" else "right"
            self._stall_since = None
            self._last_action_dir = "backward"
            return ControlAction(direction="backward", speed=45)

        path = self.planner.plan()
        if not path:
            # Fallback: steer directly toward goal if planner has no path yet
            tx, ty = goal
        else:
            tx, ty = self._pick_target_waypoint(pose.x, pose.y, path)

        target_heading = math.atan2(ty - pose.y, tx - pose.x)
        heading_err = wrap_angle(target_heading - pose.theta)

        if abs(heading_err) > 0.35:  # ~20 deg
            direction = "left" if heading_err > 0.0 else "right"
            self._last_action_dir = direction
            return ControlAction(direction=direction, speed=self.turn_speed)

        speed = self.cruise_speed
        if dist_to_goal < 0.40:
            speed = max(35, int(self.cruise_speed * (dist_to_goal / 0.40)))
        if 0.0 < obs.distance_cm < 50.0:
            speed = min(speed, 40)

        self._last_action_dir = "forward"
        return ControlAction(direction="forward", speed=speed)
