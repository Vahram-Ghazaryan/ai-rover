"""Static contract & pinout verification tests for ESP32-S3 firmware (ROV-021 / ROV-022)."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIRMWARE_DIR = ROOT / "firmware"
CONFIG_H = FIRMWARE_DIR / "include" / "config.h"
WS_COMMS_CPP = FIRMWARE_DIR / "src" / "ws_comms.cpp"
CAM_STREAM_CPP = FIRMWARE_DIR / "src" / "camera_stream.cpp"
MAIN_CPP = FIRMWARE_DIR / "src" / "main.cpp"


def test_required_firmware_files_exist() -> None:
    expected = [
        "platformio.ini",
        "include/config.h",
        "include/motor_control.h",
        "src/motor_control.cpp",
        "include/sensors.h",
        "src/sensors.cpp",
        "include/safety.h",
        "src/safety.cpp",
        "include/camera_stream.h",
        "src/camera_stream.cpp",
        "include/ws_comms.h",
        "src/ws_comms.cpp",
        "src/main.cpp",
    ]
    for rel in expected:
        assert (FIRMWARE_DIR / rel).is_file(), f"Missing firmware file: {rel}"


def test_n16r8_pinout_has_no_forbidden_psram_or_usb_pins() -> None:
    """Verify zero references to forbidden N16R8 Octal PSRAM (35-37) or USB (19-20) pins."""
    text = CONFIG_H.read_text(encoding="utf-8")
    pin_assignments = re.findall(r"constexpr\s+int\s+\w*PIN\w*\s*=\s*(-?\d+)\s*;", text)
    assert len(pin_assignments) >= 24, "Expected OV2640 + L298N + HC-SR04 + LM393 pin definitions"

    used_pins = [int(p) for p in pin_assignments if int(p) >= 0]
    forbidden = {19, 20, 35, 36, 37}
    assert forbidden.isdisjoint(used_pins), f"Forbidden pin(s) used: {forbidden.intersection(used_pins)}"
    assert len(used_pins) == len(set(used_pins)), "Duplicate GPIO pin assignment detected"

    # Also verify no literal GPIO 35/36/37/19/20 pin assignments anywhere in firmware/
    for path in list((FIRMWARE_DIR / "include").glob("*.h")) + list((FIRMWARE_DIR / "src").glob("*.cpp")):
        src = path.read_text(encoding="utf-8")
        for line in src.splitlines():
            code = line.split("//", 1)[0]
            assert not re.search(r"GPIO_NUM_(19|20|35|36|37)\b", code), f"Forbidden GPIO macro in {path}"


def test_trd_peripheral_pin_mapping_and_constants() -> None:
    text = CONFIG_H.read_text(encoding="utf-8")
    expected_pins = {
        "MOTOR_ENA_PIN": 1,
        "MOTOR_IN1_PIN": 2,
        "MOTOR_IN2_PIN": 42,
        "MOTOR_IN3_PIN": 41,
        "MOTOR_IN4_PIN": 40,
        "MOTOR_ENB_PIN": 39,
        "SONAR_TRIG_PIN": 14,
        "SONAR_ECHO_PIN": 21,
        "ENC_LEFT_PIN": 47,
        "ENC_RIGHT_PIN": 48,
        "PWM_MIN": 70,
        "PWM_MAX": 153,
        "WATCHDOG_TIMEOUT_MS": 500,
    }
    for name, val in expected_pins.items():
        assert re.search(rf"\b{name}\s*=\s*{val}\b", text), f"{name} != {val} in config.h"


def test_ws_json_schema_matches_backend_and_simulator() -> None:
    ws_src = WS_COMMS_CPP.read_text(encoding="utf-8")
    # Outgoing telemetry keys (TRD §6.2)
    for key in [
        '"type"',
        '"telemetry"',
        '"ts_ms"',
        '"distance_cm"',
        '"left_ticks"',
        '"right_ticks"',
        '"left_tps"',
        '"right_tps"',
        '"emergency_stop"',
        '"wifi_rssi"',
    ]:
        assert key in ws_src, f"Missing telemetry field {key} in ws_comms.cpp"

    # Incoming command types (TRD §6.2 + ROV-014/022 config)
    for msg_type in ['"cmd"', '"diff_cmd"', '"ping"', '"config"']:
        assert msg_type in ws_src, f"Missing incoming message handler {msg_type} in ws_comms.cpp"

    # MJPEG boundary matches Virtual Rover & TRD §6.1
    cam_src = CAM_STREAM_CPP.read_text(encoding="utf-8")
    assert "123456789000000000000987654321" in cam_src


def test_dual_core_freertos_task_pinning() -> None:
    main_src = MAIN_CPP.read_text(encoding="utf-8")
    for task_name in [
        "ControlAndSafetyTask",
        "UltrasonicTask",
        "WiFiAndWsTask",
        "CameraStreamTask",
    ]:
        assert task_name in main_src, f"Missing FreeRTOS task {task_name} in main.cpp"
