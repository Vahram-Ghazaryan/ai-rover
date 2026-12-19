#include "ws_comms.h"

#include <Arduino.h>
#include <ArduinoJson.h>
#include <ESPmDNS.h>
#include <WiFi.h>
#include <algorithm>
#include <cmath>
#include <cstring>
#include <esp_wifi.h>

#include "config.h"

namespace rover {

namespace {

Direction parseDirection(const char* dir) {
    if (dir == nullptr) {
        return Direction::Stop;
    }
    if (std::strcmp(dir, "forward") == 0) return Direction::Forward;
    if (std::strcmp(dir, "backward") == 0) return Direction::Backward;
    if (std::strcmp(dir, "left") == 0) return Direction::Left;
    if (std::strcmp(dir, "right") == 0) return Direction::Right;
    return Direction::Stop;
}

}  // namespace

WsComms::WsComms()
    : server_(config::WS_SERVER_PORT),
      ws_(config::WS_ENDPOINT_PATH),
      sharedState_(nullptr),
      apMode_(false) {}

void WsComms::initWiFi() {
    WiFi.mode(WIFI_STA);
    WiFi.begin(config::WIFI_SSID, config::WIFI_PASSWORD);
    Serial.printf("[WIFI] Connecting to SSID '%s'...\n", config::WIFI_SSID);

    const uint32_t startMs = millis();
    while (WiFi.status() != WL_CONNECTED &&
           (millis() - startMs) < config::WIFI_CONNECT_TIMEOUT_MS) {
        delay(200);
    }

    if (WiFi.status() == WL_CONNECTED) {
        apMode_ = false;
        esp_wifi_set_ps(WIFI_PS_NONE);  // Minimize Wi-Fi latency (TRD §5.3)
        Serial.printf("[WIFI] Connected STA IP: %s\n", WiFi.localIP().toString().c_str());

        if (MDNS.begin(config::MDNS_HOSTNAME)) {
            MDNS.addService("http", "tcp", config::WS_SERVER_PORT);
            MDNS.addService("http", "tcp", config::STREAM_SERVER_PORT);
            Serial.printf("[WIFI] mDNS active: http://%s.local\n", config::MDNS_HOSTNAME);
        }
    } else {
        apMode_ = true;
        WiFi.disconnect(true);
        WiFi.mode(WIFI_AP);
        const IPAddress apIp(192, 168, 4, 1);
        const IPAddress apGw(192, 168, 4, 1);
        const IPAddress apMask(255, 255, 255, 0);
        WiFi.softAPConfig(apIp, apGw, apMask);
        WiFi.softAP(config::AP_SSID, config::AP_PASSWORD);
        esp_wifi_set_ps(WIFI_PS_NONE);
        Serial.printf("[WIFI] Fallback AP started: SSID='%s' IP=%s\n",
                      config::AP_SSID,
                      WiFi.softAPIP().toString().c_str());
    }
}

void WsComms::begin(SharedRoverState* sharedState) {
    sharedState_ = sharedState;
    initWiFi();

    ws_.onEvent([this](
                    AsyncWebSocket* server,
                    AsyncWebSocketClient* client,
                    AwsEventType type,
                    void* arg,
                    uint8_t* data,
                    size_t len) {
        this->handleWsEvent(server, client, type, arg, data, len);
    });

    server_.addHandler(&ws_);
    server_.on("/health", HTTP_GET, [this](AsyncWebServerRequest* request) {
        JsonDocument doc;
        doc["status"] = "ok";
        doc["mode"] = apMode_ ? "AP" : "STA";
        doc["ip"] = apMode_ ? WiFi.softAPIP().toString() : WiFi.localIP().toString();
        String out;
        serializeJson(doc, out);
        request->send(200, "application/json", out);
    });

    server_.begin();
    Serial.printf("[WS] Control & telemetry WebSocket server started on :%u%s\n",
                  config::WS_SERVER_PORT,
                  config::WS_ENDPOINT_PATH);
}

void WsComms::handleWsEvent(
    AsyncWebSocket* /*server*/,
    AsyncWebSocketClient* client,
    AwsEventType type,
    void* arg,
    uint8_t* data,
    size_t len) {
    if (type == WS_EVT_CONNECT) {
        Serial.printf("[WS] Client #%u connected from %s\n",
                      client->id(),
                      client->remoteIP().toString().c_str());
    } else if (type == WS_EVT_DISCONNECT) {
        Serial.printf("[WS] Client #%u disconnected\n", client->id());
    } else if (type == WS_EVT_DATA) {
        auto* info = reinterpret_cast<AwsFrameInfo*>(arg);
        if (info->final && info->index == 0 && info->len == len && info->opcode == WS_TEXT) {
            handleJsonMessage(client, data, len);
        }
    }
}

void WsComms::handleJsonMessage(
    AsyncWebSocketClient* client,
    const uint8_t* data,
    size_t len) {
    if (sharedState_ == nullptr || len == 0) {
        return;
    }

    JsonDocument doc;
    const DeserializationError err = deserializeJson(doc, data, len);
    if (err) {
        return;
    }

    const char* msgType = doc["type"] | "";
    const uint32_t nowMs = millis();

    if (std::strcmp(msgType, "cmd") == 0) {
        MotorCommand cmd{};
        cmd.mode = CommandMode::Discrete;
        cmd.direction = parseDirection(doc["direction"] | "stop");
        const int speedRaw = doc["speed"] | 0;
        cmd.speed = static_cast<uint8_t>(std::clamp(speedRaw, 0, 100));

        portENTER_CRITICAL(&sharedState_->mux);
        sharedState_->command = cmd;
        sharedState_->lastActivityMs = nowMs;
        sharedState_->hasActivity = true;
        portEXIT_CRITICAL(&sharedState_->mux);
    } else if (std::strcmp(msgType, "diff_cmd") == 0) {
        MotorCommand cmd{};
        cmd.mode = CommandMode::Differential;
        const int ls = doc["left_speed"] | 0;
        const int rs = doc["right_speed"] | 0;
        cmd.leftSpeed = static_cast<int8_t>(std::clamp(ls, -100, 100));
        cmd.rightSpeed = static_cast<int8_t>(std::clamp(rs, -100, 100));

        portENTER_CRITICAL(&sharedState_->mux);
        sharedState_->command = cmd;
        sharedState_->lastActivityMs = nowMs;
        sharedState_->hasActivity = true;
        portEXIT_CRITICAL(&sharedState_->mux);
    } else if (std::strcmp(msgType, "ping") == 0) {
        portENTER_CRITICAL(&sharedState_->mux);
        sharedState_->lastActivityMs = nowMs;
        sharedState_->hasActivity = true;
        portEXIT_CRITICAL(&sharedState_->mux);

        if (client != nullptr && !doc["ts"].isNull()) {
            JsonDocument pong;
            pong["type"] = "pong";
            pong["ts"] = doc["ts"];
            char buf[96];
            const size_t n = serializeJson(pong, buf, sizeof(buf));
            if (n > 0) {
                client->text(buf, n);
            }
        }
    } else if (std::strcmp(msgType, "config") == 0) {
        const bool hasKp = !doc["pid_kp"].isNull();
        const bool hasKi = !doc["pid_ki"].isNull();
        const bool hasRes = !doc["resolution"].isNull();

        portENTER_CRITICAL(&sharedState_->mux);
        if (hasKp) {
            sharedState_->pidKp = doc["pid_kp"].as<float>();
            sharedState_->pidUpdated = true;
        }
        if (hasKi) {
            sharedState_->pidKi = doc["pid_ki"].as<float>();
            sharedState_->pidUpdated = true;
        }
        if (hasRes) {
            const char* resStr = doc["resolution"] | "QVGA";
            sharedState_->useVga = (std::strcmp(resStr, "VGA") == 0 || std::strcmp(resStr, "vga") == 0);
            sharedState_->resolutionUpdated = true;
        }
        portEXIT_CRITICAL(&sharedState_->mux);
    }
}

void WsComms::broadcastTelemetry() {
    if (sharedState_ == nullptr || ws_.count() == 0) {
        return;
    }

    TelemetryPacket snap{};
    portENTER_CRITICAL(&sharedState_->mux);
    snap = sharedState_->telemetry;
    portEXIT_CRITICAL(&sharedState_->mux);

    const int rssi = apMode_ ? -40 : static_cast<int>(WiFi.RSSI());

    // Exact TRD §6.2 telemetry schema
    JsonDocument doc;
    doc["type"] = "telemetry";
    doc["ts_ms"] = snap.tsMs;
    doc["distance_cm"] = std::round(snap.distanceCm * 100.0f) / 100.0f;
    doc["left_ticks"] = snap.leftTicks;
    doc["right_ticks"] = snap.rightTicks;
    doc["left_tps"] = std::round(snap.leftTps * 100.0f) / 100.0f;
    doc["right_tps"] = std::round(snap.rightTps * 100.0f) / 100.0f;
    doc["emergency_stop"] = snap.emergencyStop;
    doc["wifi_rssi"] = rssi;

    char payload[256];
    const size_t n = serializeJson(doc, payload, sizeof(payload));
    if (n > 0) {
        ws_.textAll(payload, n);
    }
}

void WsComms::cleanupClients() {
    ws_.cleanupClients();
}

}  // namespace rover
