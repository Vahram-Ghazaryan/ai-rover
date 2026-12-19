#include "camera_stream.h"

#include <Arduino.h>
#include <cstdio>
#include <cstring>
#include <esp_camera.h>
#include <esp_http_server.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>

#include "config.h"

namespace rover {

namespace {

constexpr const char* kStreamContentType =
    "multipart/x-mixed-replace;boundary=123456789000000000000987654321";
constexpr const char* kStreamBoundary =
    "\r\n--123456789000000000000987654321\r\n";
constexpr const char* kStreamPartHeader =
    "Content-Type: image/jpeg\r\nContent-Length: %u\r\n\r\n";

esp_err_t streamHandler(httpd_req_t* req) {
    esp_err_t res = httpd_resp_set_type(req, kStreamContentType);
    if (res != ESP_OK) {
        return res;
    }
    httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
    httpd_resp_set_hdr(req, "Cache-Control", "no-cache, private");
    httpd_resp_set_hdr(req, "Pragma", "no-cache");

    char partBuf[96];

    while (true) {
        const TickType_t startTick = xTaskGetTickCount();
        camera_fb_t* fb = esp_camera_fb_get();
        if (fb == nullptr) {
            Serial.println("[CAM] Frame capture failed");
            vTaskDelay(pdMS_TO_TICKS(20));
            continue;
        }

        res = httpd_resp_send_chunk(req, kStreamBoundary, std::strlen(kStreamBoundary));
        if (res == ESP_OK) {
            const int hdrLen = std::snprintf(
                partBuf,
                sizeof(partBuf),
                kStreamPartHeader,
                static_cast<unsigned int>(fb->len));
            res = httpd_resp_send_chunk(req, partBuf, hdrLen);
        }
        if (res == ESP_OK) {
            res = httpd_resp_send_chunk(
                req,
                reinterpret_cast<const char*>(fb->buf),
                fb->len);
        }

        esp_camera_fb_return(fb);

        if (res != ESP_OK) {
            break;
        }

        // Pace stream to ~20-25 FPS to avoid saturating Wi-Fi
        const TickType_t elapsed = xTaskGetTickCount() - startTick;
        const TickType_t targetTicks = pdMS_TO_TICKS(config::STREAM_FRAME_DELAY_MS);
        if (elapsed < targetTicks) {
            vTaskDelay(targetTicks - elapsed);
        }
    }

    return res;
}

}  // namespace

CameraStreamer::CameraStreamer()
    : streamHttpd_(nullptr),
      initialized_(false) {}

bool CameraStreamer::begin() {
    camera_config_t camCfg{};
    camCfg.ledc_channel = LEDC_CHANNEL_2;  // Avoid motor PWM channels 0 & 1
    camCfg.ledc_timer = LEDC_TIMER_1;
    camCfg.pin_d0 = config::CAM_PIN_Y2;
    camCfg.pin_d1 = config::CAM_PIN_Y3;
    camCfg.pin_d2 = config::CAM_PIN_Y4;
    camCfg.pin_d3 = config::CAM_PIN_Y5;
    camCfg.pin_d4 = config::CAM_PIN_Y6;
    camCfg.pin_d5 = config::CAM_PIN_Y7;
    camCfg.pin_d6 = config::CAM_PIN_Y8;
    camCfg.pin_d7 = config::CAM_PIN_Y9;
    camCfg.pin_xclk = config::CAM_PIN_XCLK;
    camCfg.pin_pclk = config::CAM_PIN_PCLK;
    camCfg.pin_vsync = config::CAM_PIN_VSYNC;
    camCfg.pin_href = config::CAM_PIN_HREF;
    camCfg.pin_sccb_sda = config::CAM_PIN_SIOD;
    camCfg.pin_sccb_scl = config::CAM_PIN_SIOC;
    camCfg.pin_pwdn = config::CAM_PIN_PWDN;
    camCfg.pin_reset = config::CAM_PIN_RESET;
    camCfg.xclk_freq_hz = config::CAMERA_XCLK_FREQ_HZ;
    camCfg.pixel_format = PIXFORMAT_JPEG;
    camCfg.frame_size = FRAMESIZE_QVGA;  // 320x240 default (TRD §5.4)
    camCfg.jpeg_quality = config::CAMERA_JPEG_QUALITY;
    camCfg.fb_count = config::CAMERA_FB_COUNT;
    camCfg.fb_location = CAMERA_FB_IN_PSRAM;
    camCfg.grab_mode = CAMERA_GRAB_LATEST;

    const esp_err_t err = esp_camera_init(&camCfg);
    if (err != ESP_OK) {
        Serial.printf("[CAM] esp_camera_init failed: 0x%x\n", err);
        initialized_ = false;
        return false;
    }

    initialized_ = true;
    Serial.println("[CAM] OV2640 initialized (QVGA, PSRAM double-buffered)");
    return true;
}

bool CameraStreamer::setResolution(bool useVga) {
    if (!initialized_) {
        return false;
    }
    sensor_t* sensor = esp_camera_sensor_get();
    if (sensor == nullptr) {
        return false;
    }
    const framesize_t target = useVga ? FRAMESIZE_VGA : FRAMESIZE_QVGA;
    return sensor->set_framesize(sensor, target) == 0;
}

bool CameraStreamer::startStreamServer() {
    if (!initialized_) {
        return false;
    }
    if (streamHttpd_ != nullptr) {
        return true;
    }

    httpd_config_t httpdCfg = HTTPD_DEFAULT_CONFIG();
    httpdCfg.server_port = config::STREAM_SERVER_PORT;
    httpdCfg.ctrl_port = config::STREAM_SERVER_PORT + 32700;
    httpdCfg.core_id = 0;  // Pin HTTP stream server to Core 0 (TRD §5.2)
    httpdCfg.task_priority = config::TASK_PRIO_CAMERA;
    httpdCfg.stack_size = 8192;

    httpd_uri_t streamUri{};
    streamUri.uri = config::STREAM_ENDPOINT_PATH;
    streamUri.method = HTTP_GET;
    streamUri.handler = streamHandler;
    streamUri.user_ctx = nullptr;

    httpd_handle_t httpd = nullptr;
    if (httpd_start(&httpd, &httpdCfg) == ESP_OK) {
        streamHttpd_ = httpd;
        httpd_register_uri_handler(httpd, &streamUri);
        Serial.printf("[CAM] MJPEG stream server started on :%u%s\n",
                      config::STREAM_SERVER_PORT,
                      config::STREAM_ENDPOINT_PATH);
        return true;
    }

    Serial.println("[CAM] Failed to start MJPEG stream HTTP server");
    return false;
}

}  // namespace rover
