"""Unit tests for virtual 4WD skid-steer physics, encoders, PI sync, and safety."""

from rover_sim.firmware_logic import VirtualFirmware
from rover_sim.physics import RoverChassisParams, RoverPhysics
from rover_sim.sensors import VirtualUltrasonic
from rover_sim.world import ArenaWorld, SceneObject


def _make_open_rover(
    asymmetry: float = 0.95, pi_enabled: bool = True
) -> tuple[ArenaWorld, RoverPhysics, VirtualUltrasonic, VirtualFirmware]:
    world = ArenaWorld(width_m=10.0, height_m=10.0, spawn_x=1.0, spawn_y=5.0, spawn_theta=0.0)
    params = RoverChassisParams(left_motor_gain=1.0, right_motor_gain=asymmetry)
    physics = RoverPhysics(world=world, params=params)
    ultrasonic = VirtualUltrasonic(noise_std_cm=0.0)
    fw = VirtualFirmware(
        physics=physics,
        ultrasonic=ultrasonic,
        kp=1.2,
        ki=0.4,
        pi_enabled=pi_enabled,
    )
    return world, physics, ultrasonic, fw


def test_straight_line_pi_keeps_lateral_drift_under_10cm_over_3m() -> None:
    """With 5% motor asymmetry and PI enabled, 3.0 m forward has < 10 cm lateral drift."""
    _, physics, _, fw = _make_open_rover(asymmetry=0.95, pi_enabled=True)
    start_y = physics.y

    steps = 0
    while (physics.x - 1.0) < 3.0 and steps < 2000:
        if steps % 5 == 0:
            fw.apply_cmd("forward", 60)
        fw.tick(dt=0.02)
        steps += 1

    assert (physics.x - 1.0) >= 3.0
    lateral_drift_cm = abs(physics.y - start_y) * 100.0
    assert lateral_drift_cm < 10.0, f"Lateral drift was {lateral_drift_cm:.2f} cm"


def test_ultrasonic_collision_reflex_halts_forward_and_allows_reverse() -> None:
    """Approaching < 15.0 cm halts forward within 20 ms, sets E-stop, and allows reverse."""
    world = ArenaWorld(width_m=6.0, height_m=6.0, spawn_x=1.0, spawn_y=3.0, spawn_theta=0.0)
    # Place obstacle front face at x = 1.24 m (front bumper at 1.0 + 0.1275 = 1.1275 -> 11.25 cm)
    world.objects.append(
        SceneObject(kind="box", x=1.49, y=3.0, width=0.5, depth=0.5, height=0.4)
    )
    physics = RoverPhysics(world=world)
    ultrasonic = VirtualUltrasonic(noise_std_cm=0.0)
    fw = VirtualFirmware(physics=physics, ultrasonic=ultrasonic)

    # First tick triggers 15 Hz ultrasonic measurement (< 15 cm) and active brake
    fw.apply_cmd("forward", 70)
    telemetry = fw.tick(dt=0.02)

    assert telemetry["distance_cm"] < 15.0
    assert telemetry["emergency_stop"] is True
    assert telemetry["left_tps"] == 0.0
    assert telemetry["right_tps"] == 0.0
    assert physics.x == 1.0

    # Reversing away must be permitted even while close
    fw.apply_cmd("backward", 60)
    rev_telemetry = fw.tick(dt=0.02)
    assert rev_telemetry["left_tps"] > 0.0
    assert rev_telemetry["right_tps"] > 0.0
    assert physics.x < 1.0


def test_watchdog_stops_wheels_within_500ms() -> None:
    """Stopping command/ping updates halts wheel velocities within 500 ms."""
    _, _, _, fw = _make_open_rover()
    fw.apply_cmd("forward", 80)
    t1 = fw.tick(dt=0.02)
    assert t1["left_tps"] > 0.0

    # Advance 520 ms (26 ticks) without any new cmd or ping
    for _ in range(26):
        t = fw.tick(dt=0.02)

    assert fw.watchdog_triggered is True
    assert t["left_tps"] == 0.0
    assert t["right_tps"] == 0.0


def test_one_full_wheel_revolution_equals_20_ticks() -> None:
    """1 full wheel revolution (pi * 65 mm) increments left_ticks/right_ticks by 20."""
    world = ArenaWorld(width_m=10.0, height_m=10.0, spawn_x=1.0, spawn_y=5.0, spawn_theta=0.0)
    params = RoverChassisParams(left_motor_gain=1.0, right_motor_gain=1.0)
    physics = RoverPhysics(world=world, params=params)

    target_dist = params.wheel_circumference_m
    dt = 0.002
    traveled = 0.0
    while traveled < target_dist:
        prev_x = physics.x
        physics.step(pwm_left=120.0, pwm_right=120.0, dt=dt)
        traveled += physics.x - prev_x

    # Should be 20 ticks for 1 revolution (allow ±1 tick from discrete dt overshoot)
    assert 20 <= physics.left_ticks <= 21
    assert 20 <= physics.right_ticks <= 21
