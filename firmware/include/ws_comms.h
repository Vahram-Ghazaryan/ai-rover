#pragma once

#include <ESPAsyncWebServer.h>
#include <cstdint>
#include <freertos/FreeRTOS.h>
#include <freertos/portmacro.h>

#include "motor_control.h"

namespace rover {

struct TelemetryPacket {
    uint32_t tsMs = 0;
    float distanceCm = 400.0f;
    int64_t leftTicks = 0;
    int64_t rightTicks = 0;
    float leftTps = 0.0f;
    float rightTps = 0.0f;
    bool emergencyStop = false;
};

struct SharedRoverState {
    portMUX_TYPE mux = portMUX_INITIALIZER_UNLOCKED;

    // Core 0 -> Core 1
    MotorCommand command{};
    uint32_t lastActivityMs = 0;
    bool hasActivity = false;

    bool pidUpdated = false;
    float pidKp = 1.2f;
    float pidKi = 0.4f;

    // Core 0 -> CameraStreamTask
    bool resolutionUpdated = false;
    bool useVga = false;

    // Core 1 -> Core 0
    TelemetryPacket telemetry{};
};

class WsComms {
public:
    WsComms();

    void begin(SharedRoverState* sharedState);
    void broadcastTelemetry();
    void cleanupClients();
    bool isApMode() const { return apMode_; }

private:
    void initWiFi();
    void handleWsEvent(
        AsyncWebSocket* server,
        AsyncWebSocketClient* client,
        AwsEventType type,
        void* arg,
        uint8_t* data,
        size_t len);
    void handleJsonMessage(AsyncWebSocketClient* client, const uint8_t* data, size_t len);

    AsyncWebServer server_;
    AsyncWebSocket ws_;
    SharedRoverState* sharedState_;
    bool apMode_;
};

}  // namespace rover
