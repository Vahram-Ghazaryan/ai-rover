"""20 Hz NavigationManager coordinating policies, mode transitions, and RoverWS commands."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
import time
from typing import Any

from app.comms.rover_ws import RoverWebSocketClient
from app.core.state import VALID_MODES, NavigationMode, RoverState
from app.navigation.base import BaseNavigationPolicy, ControlAction, Observation
from app.navigation.manual_policy import ManualPolicy
from app.navigation.odometry_mapper import OdometryMapper, wrap_angle
from app.navigation.path_planner import GoalNavigationPolicy, PathPlanner
from app.navigation.rule_policy import RuleBasedYoloPolicy

logger = logging.getLogger(__name__)


class NavigationManager:
    """Runs the 20 Hz navigation loop and enforces safe mode transitions."""

    def __init__(
        self,
        state: RoverState,
        rover_ws: RoverWebSocketClient,
        loop_hz: int = 20,
        manual_policy: ManualPolicy | None = None,
        safety_logger: Any | None = None,
    ) -> None:
        self.state = state
        self.rover_ws = rover_ws
        self.loop_hz = max(1, loop_hz)
        self.manual_policy = manual_policy or ManualPolicy()
        self.safety_logger = safety_logger

        self._policies: dict[str, BaseNavigationPolicy] = {
            "MANUAL": self.manual_policy,
        }
        self.mapper = OdometryMapper()
        self.planner = PathPlanner(self.mapper)
        self.goal_policy = GoalNavigationPolicy(self.mapper, self.planner)
        self._clear_corridor_policy = RuleBasedYoloPolicy(
            state=self.state, mapper=self.mapper
        )
        self._explore_target: tuple[float, float] | None = None
        self._explore_target_until: float = 0.0
        self.state.set_map_snapshot_provider(self.get_map_snapshot)

        self._mode_lock = asyncio.Lock()
        self._running = False
        self._task: asyncio.Task[None] | None = None

    def get_map_snapshot(self) -> dict[str, Any]:
        return self.mapper.to_map_snapshot(
            goal=self.planner.goal,
            path=self.planner.current_path,
            algorithm=self.planner.algorithm,
            goal_reached=self.planner.goal_reached,
        )

    async def set_goal(
        self, x: float, y: float, algorithm: str | None = None
    ) -> list[tuple[float, float]]:
        path = self.planner.set_goal(x, y, algorithm=algorithm)
        if self.state.mode not in ("AUTO_RULE", "AUTO_RL"):
            await self.set_mode("AUTO_RULE")
        return path

    def clear_goal(self) -> None:
        self.planner.clear_goal()
        self.goal_policy.reset()

    def reset_map(self) -> None:
        self.mapper.reset()
        self.planner.clear_goal()
        self.goal_policy.reset()

    def register_policy(self, mode: NavigationMode, policy: BaseNavigationPolicy) -> None:
        """Register or replace a policy for a given navigation mode."""
        if mode not in VALID_MODES or mode == "STOP":
            raise ValueError(f"Cannot register policy for mode: {mode}")
        self._policies[mode] = policy

    def start(self) -> None:
        """Start the 20 Hz navigation loop task."""
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._run_loop(), name="navigation_loop")

    async def stop(self) -> None:
        """Stop the navigation loop and send a final stop command."""
        self._running = False
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        await self.rover_ws.send_stop()

    async def set_mode(self, mode: NavigationMode) -> None:
        """Transition navigation mode safely, sending an immediate stop packet first."""
        if mode not in VALID_MODES:
            raise ValueError(f"Invalid navigation mode: {mode}")

        async with self._mode_lock:
            prev_mode = self.state.mode
            # Always send immediate stop before engaging any new policy or entering STOP
            await self.rover_ws.send_stop()

            current_policy = self._policies.get(prev_mode)
            if current_policy is not None:
                current_policy.reset()

            next_policy = self._policies.get(mode)
            if next_policy is not None:
                next_policy.reset()
            self._clear_corridor_policy.reset()
            self._explore_target = None
            self._explore_target_until = 0.0

            self.state.set_mode(mode)
            logger.info("Navigation mode switched to %s", mode)
            if prev_mode != mode and self.safety_logger is not None:
                with contextlib.suppress(Exception):
                    await self.safety_logger.log_event(
                        event_type="MODE_CHANGE",
                        severity="INFO",
                        details={"from_mode": prev_mode, "to_mode": mode},
                    )

    async def emergency_stop(self) -> None:
        """Force STOP mode and immediately dispatch stop command to the rover."""
        prev_mode = self.state.mode
        await self.set_mode("STOP")
        if self.safety_logger is not None:
            telemetry = self.state.get_telemetry()
            last_cmd = self.state.get_last_command()
            with contextlib.suppress(Exception):
                await self.safety_logger.log_event(
                    event_type="EMERGENCY_STOP",
                    severity="CRITICAL",
                    details={
                        "source": "operator_estop",
                        "distance_cm": telemetry.distance_cm,
                        "mode": prev_mode,
                        "last_speed": int(last_cmd.get("speed", 0)),
                    },
                )

    def handle_manual_input(
        self,
        direction: str,
        speed: int,
        max_throttle: int | None = None,
    ) -> None:
        """Forward manual operator input to ManualPolicy."""
        if max_throttle is not None:
            self.manual_policy.set_max_throttle(max_throttle)
        self.manual_policy.set_input(direction=direction, speed=speed)

    def _build_observation(self) -> Observation:
        frame_bgr, _ = self.state.get_raw_frame()
        detections = self.state.get_detections()
        telemetry = self.state.get_telemetry()
        return Observation(
            frame_bgr=frame_bgr,
            detections=detections,
            distance_cm=telemetry.distance_cm,
            left_tps=telemetry.left_tps,
            right_tps=telemetry.right_tps,
            emergency_stop=telemetry.emergency_stop,
        )

    def _apply_safety_guard(
        self, action: ControlAction, obs: Observation
    ) -> ControlAction:
        if obs.emergency_stop and (
            action.direction == "forward"
            or (
                action.is_differential
                and ((action.left_speed or 0) > 0 or (action.right_speed or 0) > 0)
            )
        ):
            return ControlAction(direction="stop", speed=0)
        return action

    async def step_once(self) -> None:
        """Execute a single navigation tick (exposed for deterministic unit testing)."""
        telemetry = self.state.get_telemetry()
        last_cmd = self.state.get_last_command()
        self.mapper.update_odometry(
            left_ticks=telemetry.left_ticks,
            right_ticks=telemetry.right_ticks,
            cmd_direction=str(last_cmd.get("direction", "forward")),
            cmd_left_speed=last_cmd.get("left_speed"),
            cmd_right_speed=last_cmd.get("right_speed"),
        )
        self.mapper.update_from_ultrasonic(telemetry.distance_cm)
        detections = self.state.get_detections()
        if detections:
            self.mapper.update_from_detections(detections)

        mode = self.state.mode
        if mode == "STOP":
            if last_cmd["direction"] != "stop" or last_cmd["speed"] != 0:
                await self.rover_ws.send_stop()
            return

        if (
            mode == "AUTO_RULE"
            and self.planner.goal is not None
            and not self.planner.goal_reached
        ):
            policy: BaseNavigationPolicy | None = self.goal_policy
        else:
            policy = self._policies.get(mode)

        if policy is None:
            await self.rover_ws.send_stop()
            return

        obs = self._build_observation()
        action = policy.compute_action(obs)
        if policy is self.goal_policy and self.planner.goal_reached:
            await self.set_mode("STOP")
            return

        # Default BFS frontier exploration when no user target is set across autonomous modes:
        # drives toward unexplored interior space instead of looping around outer walls.
        if mode in ("AUTO_RULE", "AUTO_CNN", "AUTO_RL") and self.planner.goal is None:
            now = time.monotonic()
            pose = self.mapper.pose
            need_new_frontier = (
                self._explore_target is None
                or now >= self._explore_target_until
                or math.hypot(
                    self._explore_target[0] - pose.x,
                    self._explore_target[1] - pose.y,
                )
                < 0.35
            )
            if need_new_frontier:
                self._explore_target = self.mapper.find_bfs_frontier_target()
                self._explore_target_until = now + 4.0

            caution_cm = float(self.state.get_runtime_params().get("caution_cm", 40.0))
            hazard_ahead = (
                obs.emergency_stop
                or (0.0 < obs.distance_cm < caution_cm)
                or self._clear_corridor_policy._escape_phase != "idle"
            )
            if mode in ("AUTO_CNN", "AUTO_RL") and (hazard_ahead or action.direction == "stop"):
                action = self._clear_corridor_policy.compute_action(obs)
            elif (
                self._explore_target is not None
                and not hazard_ahead
                and action.direction == "forward"
            ):
                # Steer toward nearest BFS unexplored frontier
                target_heading = math.atan2(
                    self._explore_target[1] - pose.y,
                    self._explore_target[0] - pose.x,
                )
                heading_err = wrap_angle(target_heading - pose.theta)
                if abs(heading_err) > 0.35:
                    action = ControlAction(
                        direction="left" if heading_err > 0.0 else "right",
                        speed=48,
                    )

        action = self._apply_safety_guard(action, obs)

        if action.is_differential:
            await self.rover_ws.send_diff_cmd(
                left_speed=action.left_speed or 0,
                right_speed=action.right_speed or 0,
            )
        else:
            await self.rover_ws.send_cmd(
                direction=action.direction,
                speed=action.speed,
            )

    async def _run_loop(self) -> None:
        period = 1.0 / self.loop_hz
        while self._running:
            t0 = time.monotonic()
            try:
                await self.step_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.exception("Error in NavigationLoop tick: %s", exc)
            elapsed = time.monotonic() - t0
            sleep_for = period - elapsed
            if sleep_for > 0:
                await asyncio.sleep(sleep_for)
            else:
                await asyncio.sleep(0)
