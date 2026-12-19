#pragma once

#include <cstdint>

namespace rover::config {

// ============================================================================
// Wi-Fi & Network Configuration (TRD §5.3, §6.1, §6.2, §10.1)
// ============================================================================
inline constexpr const char* WIFI_SSID = "YOUR_WIFI_SSID";
inline constexpr const char* WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";
inline constexpr uint32_t WIFI_CONNECT_TIMEOUT_MS = 10000;

inline constexpr const char* AP_SSID = "4WD-Vision-Rover";
inline constexpr const char* AP_PASSWORD = "marsrover123";
inline constexpr const char* MDNS_HOSTNAME = "rover";

inline constexpr uint16_t WS_SERVER_PORT = 80;
inline constexpr uint16_t STREAM_SERVER_PORT = 81;
inline constexpr const char* WS_ENDPOINT_PATH = "/ws";
inline constexpr const char* STREAM_ENDPOINT_PATH = "/stream";
inline constexpr const char* MJPEG_BOUNDARY = "123456789000000000000987654321";

// ============================================================================
// OV2640 Camera Pin Mapping — ESP32-S3-CAM (TRD §4.2)
// ============================================================================
inline constexpr int CAM_PIN_PWDN = -1;
inline constexpr int CAM_PIN_RESET = -1;
inline constexpr int CAM_PIN_XCLK = 15;
inline constexpr int CAM_PIN_SIOD = 4;
inline constexpr int CAM_PIN_SIOC = 5;

inline constexpr int CAM_PIN_Y9 = 16;
inline constexpr int CAM_PIN_Y8 = 17;
inline constexpr int CAM_PIN_Y7 = 18;
inline constexpr int CAM_PIN_Y6 = 12;
inline constexpr int CAM_PIN_Y5 = 10;
inline constexpr int CAM_PIN_Y4 = 8;
inline constexpr int CAM_PIN_Y3 = 9;
inline constexpr int CAM_PIN_Y2 = 11;

inline constexpr int CAM_PIN_VSYNC = 6;
inline constexpr int CAM_PIN_HREF = 7;
inline constexpr int CAM_PIN_PCLK = 13;

inline constexpr int CAMERA_XCLK_FREQ_HZ = 20000000;
inline constexpr int CAMERA_JPEG_QUALITY = 12;
inline constexpr int CAMERA_FB_COUNT = 2;

// ============================================================================
// Peripheral GPIO Allocation — N16R8 Conflict-Free (TRD §4.1, §4.3)
// Avoids Octal PSRAM, strapping, and USB pins.
// ============================================================================
// L298N Dual H-Bridge Motor Driver
inline constexpr int MOTOR_ENA_PIN = 1;
inline constexpr int MOTOR_IN1_PIN = 2;
inline constexpr int MOTOR_IN2_PIN = 42;
inline constexpr int MOTOR_IN3_PIN = 41;
inline constexpr int MOTOR_IN4_PIN = 40;
inline constexpr int MOTOR_ENB_PIN = 39;

// HC-SR04 Ultrasonic Sensor (ECHO via 1k/2k voltage divider: 5V -> 3.3V)
inline constexpr int SONAR_TRIG_PIN = 14;
inline constexpr int SONAR_ECHO_PIN = 21;

// 2x LM393 Optical Wheel Encoders (powered from 3.3V, 20 slots/rev)
inline constexpr int ENC_LEFT_PIN = 47;
inline constexpr int ENC_RIGHT_PIN = 48;

// ============================================================================
// Motor PWM & Voltage Protection (TRD §1.3, §5.5, §10.1)
// 60% PWM duty cap keeps effective voltage <= 6V on 12V L298N supply.
// ============================================================================
inline constexpr uint32_t PWM_FREQUENCY_HZ = 1000;
inline constexpr uint8_t PWM_RESOLUTION_BITS = 8;
inline constexpr uint8_t PWM_CHANNEL_LEFT = 0;
inline constexpr uint8_t PWM_CHANNEL_RIGHT = 1;
inline constexpr uint8_t PWM_MIN = 70;
inline constexpr uint8_t PWM_MAX = 153;

// ============================================================================
// Safety, Ultrasonic & Encoder PI Control Constants (TRD §5.5, §10.1)
// ============================================================================
inline constexpr uint32_t WATCHDOG_TIMEOUT_MS = 500;
inline constexpr float EMERGENCY_STOP_CM = 15.0f;
inline constexpr float SONAR_MIN_VALID_CM = 1.5f;
inline constexpr float SONAR_MAX_CM = 400.0f;
inline constexpr uint32_t SONAR_ECHO_TIMEOUT_US = 25000;

inline constexpr float PID_KP = 1.2f;
inline constexpr float PID_KI = 0.4f;
inline constexpr float PID_INTEGRAL_LIMIT = 50.0f;

inline constexpr int ENCODER_SLOTS_PER_REV = 20;
inline constexpr uint32_t ENCODER_DEBOUNCE_US = 2000;  // 2 ms debounce

// ============================================================================
// FreeRTOS Dual-Core Task Timing & Priorities (TRD §5.2)
// ============================================================================
inline constexpr uint32_t CONTROL_LOOP_PERIOD_MS = 20;   // 50 Hz (Core 1)
inline constexpr uint32_t ULTRASONIC_PERIOD_MS = 66;     // 15 Hz (Core 1)
inline constexpr uint32_t TELEMETRY_PERIOD_MS = 50;      // 20 Hz (Core 0)
inline constexpr uint32_t STREAM_FRAME_DELAY_MS = 40;    // ~25 FPS target

inline constexpr uint32_t TASK_PRIO_CONTROL = 4;
inline constexpr uint32_t TASK_PRIO_ULTRASONIC = 3;
inline constexpr uint32_t TASK_PRIO_WIFI_WS = 2;
inline constexpr uint32_t TASK_PRIO_CAMERA = 1;

}  // namespace rover::config
