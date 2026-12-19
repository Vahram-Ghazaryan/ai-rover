#include <Arduino.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include "camera_stream.h"
#include "config.h"
#include "motor_control.h"
#include "safety.h"
#include "sensors.h"
#include "ws_comms.h"

namespace {

rover::SharedRoverState g_shared;
rover::MotorController g_motors;
rover::SensorHub g_sensors;
rover::SafetyMonitor g_safety;
rover::CameraStreamer g_camera;
rover::WsComms g_wsComms;

// Core 1 (Priority 4): 50 Hz deterministic control, PI wheel sync & safety failsafes
void controlAndSafetyTask(void* /*pvParameters*/) {
    TickType_t lastWake = xTaskGetTickCount();
    const TickType_t periodTicks = pdMS_TO_TICKS(rover::config::CONTROL_LOOP_PERIOD_MS);
    constexpr float dtSec = static_cast<float>(rover::config::CONTROL_LOOP_PERIOD_MS) / 1000.0f;

    while (true) {
        const uint32_t nowMs = millis();

        // 1. Read latest command & config from Core 0
        rover::MotorCommand cmd{};
        bool hasActivity = false;
        uint32_t lastActivityMs = 0;
        bool pidUpdated = false;
        float kp = rover::config::PID_KP;
        float ki = rover::config::PID_KI;

        portENTER_CRITICAL(&g_shared.mux);
        cmd = g_shared.command;
        hasActivity = g_shared.hasActivity;
        lastActivityMs = g_shared.lastActivityMs;
        if (g_shared.pidUpdated) {
            pidUpdated = true;
            kp = g_shared.pidKp;
            ki = g_shared.pidKi;
            g_shared.pidUpdated = false;
        }
        portEXIT_CRITICAL(&g_shared.mux);

        if (pidUpdated) {
            g_motors.setPidGains(kp, ki);
        }
        if (hasActivity) {
            g_safety.recordActivity(lastActivityMs);
        }

        // 2. Update wheel encoder speeds (50 Hz) and read sensor snapshot
        g_sensors.updateEncoderSpeeds(dtSec);
        const rover::SensorSnapshot sensorSnap = g_sensors.getSnapshot();

        // 3. Compute requested PWM (including PI straight-line balancing)
        const rover::MotorPwmOutput pwmOut =
            g_motors.computePwm(cmd, sensorSnap.leftTps, sensorSnap.rightTps, dtSec);

        // 4. Evaluate 500 ms watchdog and < 15.0 cm HC-SR04 forward collision reflex
        const rover::SafetyOverride overrideState =
            g_safety.evaluate(nowMs, sensorSnap.distanceCm, pwmOut.forwardIntent);

        if (overrideState == rover::SafetyOverride::None) {
            g_motors.applyPwm(pwmOut.leftPwm, pwmOut.rightPwm);
        } else {
            g_motors.activeBrake();
        }

        // 5. Publish telemetry snapshot for Core 0 20 Hz WebSocket broadcast
        rover::TelemetryPacket pkt{};
        pkt.tsMs = nowMs;
        pkt.distanceCm = sensorSnap.distanceCm;
        pkt.leftTicks = sensorSnap.leftTicks;
        pkt.rightTicks = sensorSnap.rightTicks;
        pkt.leftTps = sensorSnap.leftTps;
        pkt.rightTps = sensorSnap.rightTps;
        pkt.emergencyStop = g_safety.isEmergencyStop();

        portENTER_CRITICAL(&g_shared.mux);
        g_shared.telemetry = pkt;
        portEXIT_CRITICAL(&g_shared.mux);

        vTaskDelayUntil(&lastWake, periodTicks);
    }
}

// Core 1 (Priority 3): 15 Hz HC-SR04 non-blocking ultrasonic trigger & median filter
void ultrasonicTask(void* /*pvParameters*/) {
    TickType_t lastWake = xTaskGetTickCount();
    const TickType_t periodTicks = pdMS_TO_TICKS(rover::config::ULTRASONIC_PERIOD_MS);

    while (true) {
        g_sensors.triggerUltrasonic();
        vTaskDelayUntil(&lastWake, periodTicks);
    }
}

// Core 0 (Priority 2): 20 Hz WebSocket telemetry broadcast & client maintenance
void wifiAndWsTask(void* /*pvParameters*/) {
    TickType_t lastWake = xTaskGetTickCount();
    const TickType_t periodTicks = pdMS_TO_TICKS(rover::config::TELEMETRY_PERIOD_MS);

    while (true) {
        g_wsComms.broadcastTelemetry();
        g_wsComms.cleanupClients();
        vTaskDelayUntil(&lastWake, periodTicks);
    }
}

// Core 0 (Priority 1): Camera stream server supervision & dynamic QVGA/VGA switching
void cameraStreamTask(void* /*pvParameters*/) {
    if (g_camera.isInitialized()) {
        g_camera.startStreamServer();
    }

    while (true) {
        bool resUpdated = false;
        bool useVga = false;

        portENTER_CRITICAL(&g_shared.mux);
        if (g_shared.resolutionUpdated) {
            resUpdated = true;
            useVga = g_shared.useVga;
            g_shared.resolutionUpdated = false;
        }
        portEXIT_CRITICAL(&g_shared.mux);

        if (resUpdated) {
            g_camera.setResolution(useVga);
        }

        vTaskDelay(pdMS_TO_TICKS(100));
    }
}

}  // namespace

void setup() {
    Serial.begin(115200);
    delay(200);
    Serial.println("\n=== 4WD AI Vision Rover (ESP32-S3 N16R8) Booting ===");

    g_motors.begin();
    g_sensors.begin();
    g_camera.begin();
    g_wsComms.begin(&g_shared);

    // Pin deterministic control & ultrasonic tasks to Core 1 (TRD §5.2)
    xTaskCreatePinnedToCore(
        controlAndSafetyTask,
        "ControlAndSafetyTask",
        4096,
        nullptr,
        rover::config::TASK_PRIO_CONTROL,
        nullptr,
        1);

    xTaskCreatePinnedToCore(
        ultrasonicTask,
        "UltrasonicTask",
        3072,
        nullptr,
        rover::config::TASK_PRIO_ULTRASONIC,
        nullptr,
        1);

    // Pin Wi-Fi/WS & Camera tasks to Core 0 (TRD §5.2)
    xTaskCreatePinnedToCore(
        wifiAndWsTask,
        "WiFiAndWsTask",
        6144,
        nullptr,
        rover::config::TASK_PRIO_WIFI_WS,
        nullptr,
        0);

    xTaskCreatePinnedToCore(
        cameraStreamTask,
        "CameraStreamTask",
        4096,
        nullptr,
        rover::config::TASK_PRIO_CAMERA,
        nullptr,
        0);

    Serial.println("[BOOT] Dual-core FreeRTOS tasks started.");
}

void loop() {
    // All work is performed by pinned FreeRTOS tasks.
    vTaskDelay(pdMS_TO_TICKS(1000));
}
