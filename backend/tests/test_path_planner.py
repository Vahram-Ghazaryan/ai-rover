"""Unit and virtual-rover tests for Stage 6 OdometryMapper and A*/Dijkstra PathPlanner."""

from __future__ import annotations

import math

import pytest

from app.navigation.base import Observation
from app.navigation.odometry_mapper import CELL_FREE, CELL_OCCUPIED, OdometryMapper
from app.navigation.path_planner import GoalNavigationPolicy, PathPlanner, plan_grid_path


def test_odometry_mapper_dead_reckoning_and_raycast() -> None:
    mapper = OdometryMapper(cell_size_m=0.05, grid_cells=160)
    # Initial tick baseline
    p0 = mapper.update_odometry(0, 0, "forward")
    assert p0.x == pytest.approx(0.0)
    assert p0.y == pytest.approx(0.0)

    # Drive straight forward 20 ticks (1 wheel rev = pi * 0.065 ≈ 0.2042 m)
    p1 = mapper.update_odometry(20, 20, "forward")
    expected_dist = math.pi * 0.065
    assert p1.x == pytest.approx(expected_dist, abs=1e-3)
    assert p1.y == pytest.approx(0.0, abs=1e-3)
    assert p1.theta == pytest.approx(0.0, abs=1e-3)

    # Ultrasonic obstacle at 100 cm ahead
    mapper.update_from_ultrasonic(100.0)
    grid = mapper.get_grid_copy()
    occ_cell = mapper.world_to_grid(p1.x + 1.0 + 0.12, 0.0)
    assert occ_cell is not None
    assert grid[occ_cell[1], occ_cell[0]] == CELL_OCCUPIED

    mid_cell = mapper.world_to_grid(p1.x + 0.5, 0.0)
    assert mid_cell is not None
    assert grid[mid_cell[1], mid_cell[0]] == CELL_FREE


@pytest.mark.parametrize("algorithm", ["astar", "dijkstra"])
def test_astar_and_dijkstra_avoid_obstacle(algorithm: str) -> None:
    mapper = OdometryMapper(cell_size_m=0.05, grid_cells=120, inflation_radius_m=0.08)
    # Place a vertical wall across x = 0.80 m from y = -0.50 m to y = +0.50 m
    for iy in range(-10, 11):
        mapper.mark_obstacle_world(0.80, iy * 0.05)

    inflated = mapper.get_inflated_grid()
    start = mapper.world_to_grid(0.0, 0.0)
    goal = mapper.world_to_grid(1.60, 0.0)
    assert start is not None and goal is not None

    path = plan_grid_path(inflated, start, goal, algorithm=algorithm)  # type: ignore[arg-type]
    assert len(path) > 2
    assert path[0] == start
    assert path[-1] == goal
    # Every cell in the path must be collision-free in the inflated grid
    for gx, gy in path:
        assert not inflated[gy, gx]
    # Path must detour around the wall (|y| > 0.50 m at some point)
    world_ys = [mapper.grid_to_world(gx, gy)[1] for gx, gy in path]
    assert max(abs(y) for y in world_ys) > 0.50


def test_dynamic_replanning_when_new_obstacle_appears() -> None:
    mapper = OdometryMapper(cell_size_m=0.05, grid_cells=120, inflation_radius_m=0.08)
    planner = PathPlanner(mapper, algorithm="astar")

    initial_path = planner.set_goal(1.5, 0.0)
    assert len(initial_path) >= 2
    # Initially straight along y ≈ 0
    assert all(abs(y) < 0.15 for _x, y in initial_path)

    # Suddenly place an obstacle directly on the planned path at (0.75, 0.0)
    for iy in range(-4, 5):
        mapper.mark_obstacle_world(0.75, iy * 0.05)

    replanned = planner.plan()
    assert len(replanned) >= 2
    inflated = mapper.get_inflated_grid()
    for wx, wy in replanned:
        cell = mapper.world_to_grid(wx, wy)
        assert cell is not None
        assert not inflated[cell[1], cell[0]]
    # New path detours around y = 0
    assert max(abs(y) for _x, y in replanned) > 0.20


def test_virtual_rover_goal_navigation_around_obstacle() -> None:
    """Drive Virtual RoverPhysics around an intermediate obstacle to within 15 cm of goal."""
    from rover_sim.firmware_logic import VirtualFirmware
    from rover_sim.physics import RoverChassisParams, RoverPhysics
    from rover_sim.sensors import VirtualUltrasonic
    from rover_sim.world import ArenaWorld, SceneObject

    world = ArenaWorld(
        width_m=6.0,
        height_m=6.0,
        spawn_x=1.5,
        spawn_y=3.0,
        spawn_theta=0.0,
        objects=[
            SceneObject(
                kind="box",
                x=2.45,
                y=3.0,
                width=0.40,
                depth=0.50,
                height=0.50,
            )
        ],
    )
    params = RoverChassisParams(left_motor_gain=1.0, right_motor_gain=1.0)
    physics = RoverPhysics(world=world, params=params)
    ultrasonic = VirtualUltrasonic(noise_std_cm=0.0)
    firmware = VirtualFirmware(physics=physics, ultrasonic=ultrasonic)

    sim_time = 0.0
    mapper = OdometryMapper(cell_size_m=0.05, grid_cells=160, inflation_radius_m=0.16)
    planner = PathPlanner(mapper, algorithm="astar")
    policy = GoalNavigationPolicy(
        mapper=mapper,
        planner=planner,
        goal_tolerance_m=0.15,
        cruise_speed=60,
        turn_speed=50,
        safe_stop_cm=22.0,
        clock=lambda: sim_time,
    )

    # Goal is 1.9 m ahead in local frame (world x=3.4, y=3.0), behind the box at x=2.45
    goal_local = (1.90, 0.0)
    planner.set_goal(*goal_local, algorithm="astar")

    dt = 0.02  # 50 Hz physics
    last_dir = "stop"
    for step_idx in range(2500):  # up to 50 seconds virtual time
        sim_time += dt
        telem = firmware.tick(dt=dt)
        if step_idx % 2 == 0:  # 25 Hz / ~20 Hz nav loop
            mapper.update_odometry(
                left_ticks=int(telem["left_ticks"]),
                right_ticks=int(telem["right_ticks"]),
                cmd_direction=last_dir,
            )
            mapper.update_from_ultrasonic(float(telem["distance_cm"]))
            obs = Observation(
                frame_bgr=None,
                detections=[],
                distance_cm=float(telem["distance_cm"]),
                left_tps=float(telem["left_tps"]),
                right_tps=float(telem["right_tps"]),
                emergency_stop=bool(telem["emergency_stop"]),
            )
            action = policy.compute_action(obs)
            last_dir = action.direction
            firmware.apply_cmd(action.direction, action.speed)
            if planner.goal_reached:
                break

    assert planner.goal_reached
    pose = mapper.pose
    assert math.hypot(goal_local[0] - pose.x, goal_local[1] - pose.y) <= 0.15
