#include "sensors.h"

#include <Arduino.h>
#include <algorithm>
#include <esp_timer.h>

#include "config.h"

namespace rover {

namespace {

portMUX_TYPE g_sensorMux = portMUX_INITIALIZER_UNLOCKED;

volatile int64_t g_leftTicks = 0;
volatile int64_t g_rightTicks = 0;
volatile int64_t g_lastLeftEdgeUs = 0;
volatile int64_t g_lastRightEdgeUs = 0;

volatile int64_t g_echoRiseUs = 0;
volatile uint32_t g_echoPulseUs = 0;
volatile bool g_echoReady = false;
volatile int64_t g_lastTriggerUs = 0;

}  // namespace

SensorHub::SensorHub()
    : medianBuf_{config::SONAR_MAX_CM, config::SONAR_MAX_CM, config::SONAR_MAX_CM},
      medianIdx_(0),
      filteredDistanceCm_(config::SONAR_MAX_CM),
      prevLeftTicks_(0),
      prevRightTicks_(0),
      leftTps_(0.0f),
      rightTps_(0.0f) {}

void SensorHub::begin() {
    pinMode(config::SONAR_TRIG_PIN, OUTPUT);
    digitalWrite(config::SONAR_TRIG_PIN, LOW);
    pinMode(config::SONAR_ECHO_PIN, INPUT);

    pinMode(config::ENC_LEFT_PIN, INPUT);
    pinMode(config::ENC_RIGHT_PIN, INPUT);

    attachInterrupt(digitalPinToInterrupt(config::SONAR_ECHO_PIN), onEchoChange, CHANGE);
    attachInterrupt(digitalPinToInterrupt(config::ENC_LEFT_PIN), onLeftEncoderRise, RISING);
    attachInterrupt(digitalPinToInterrupt(config::ENC_RIGHT_PIN), onRightEncoderRise, RISING);
}

void IRAM_ATTR SensorHub::onEchoChange() {
    const int64_t nowUs = esp_timer_get_time();
    if (digitalRead(config::SONAR_ECHO_PIN) == HIGH) {
        g_echoRiseUs = nowUs;
    } else if (g_echoRiseUs > 0) {
        const int64_t width = nowUs - g_echoRiseUs;
        if (width > 0 && width <= static_cast<int64_t>(config::SONAR_ECHO_TIMEOUT_US)) {
            g_echoPulseUs = static_cast<uint32_t>(width);
            g_echoReady = true;
        }
        g_echoRiseUs = 0;
    }
}

void IRAM_ATTR SensorHub::onLeftEncoderRise() {
    const int64_t nowUs = esp_timer_get_time();
    if ((nowUs - g_lastLeftEdgeUs) >= static_cast<int64_t>(config::ENCODER_DEBOUNCE_US)) {
        g_lastLeftEdgeUs = nowUs;
        g_leftTicks++;
    }
}

void IRAM_ATTR SensorHub::onRightEncoderRise() {
    const int64_t nowUs = esp_timer_get_time();
    if ((nowUs - g_lastRightEdgeUs) >= static_cast<int64_t>(config::ENCODER_DEBOUNCE_US)) {
        g_lastRightEdgeUs = nowUs;
        g_rightTicks++;
    }
}

float SensorHub::median3(float a, float b, float c) {
    if (a > b) std::swap(a, b);
    if (b > c) std::swap(b, c);
    if (a > b) std::swap(a, b);
    return b;
}

void SensorHub::triggerUltrasonic() {
    // Consume previous echo sample if ready; otherwise handle timeout.
    bool ready = false;
    uint32_t pulseUs = 0;
    int64_t lastTrigUs = 0;

    portENTER_CRITICAL(&g_sensorMux);
    ready = g_echoReady;
    pulseUs = g_echoPulseUs;
    g_echoReady = false;
    lastTrigUs = g_lastTriggerUs;
    portEXIT_CRITICAL(&g_sensorMux);

    const int64_t nowUs = esp_timer_get_time();
    if (ready) {
        float rawCm = (static_cast<float>(pulseUs) * 0.0343f) * 0.5f;
        rawCm = std::clamp(rawCm, config::SONAR_MIN_VALID_CM, config::SONAR_MAX_CM);
        medianBuf_[medianIdx_] = rawCm;
        medianIdx_ = (medianIdx_ + 1) % 3;
        const float filtered = median3(medianBuf_[0], medianBuf_[1], medianBuf_[2]);
        portENTER_CRITICAL(&g_sensorMux);
        filteredDistanceCm_ = filtered;
        portEXIT_CRITICAL(&g_sensorMux);
    } else if (lastTrigUs > 0 && (nowUs - lastTrigUs) > static_cast<int64_t>(config::SONAR_ECHO_TIMEOUT_US)) {
        // No obstacle echo returned within timeout window -> max range
        medianBuf_[medianIdx_] = config::SONAR_MAX_CM;
        medianIdx_ = (medianIdx_ + 1) % 3;
        const float filtered = median3(medianBuf_[0], medianBuf_[1], medianBuf_[2]);
        portENTER_CRITICAL(&g_sensorMux);
        filteredDistanceCm_ = filtered;
        portEXIT_CRITICAL(&g_sensorMux);
    }

    // Emit 10 us HC-SR04 trigger pulse
    digitalWrite(config::SONAR_TRIG_PIN, LOW);
    delayMicroseconds(2);
    digitalWrite(config::SONAR_TRIG_PIN, HIGH);
    delayMicroseconds(10);
    digitalWrite(config::SONAR_TRIG_PIN, LOW);

    portENTER_CRITICAL(&g_sensorMux);
    g_lastTriggerUs = esp_timer_get_time();
    portEXIT_CRITICAL(&g_sensorMux);
}

void SensorHub::updateEncoderSpeeds(float dtSec) {
    if (dtSec <= 0.0f) {
        return;
    }

    int64_t leftNow = 0;
    int64_t rightNow = 0;
    portENTER_CRITICAL(&g_sensorMux);
    leftNow = g_leftTicks;
    rightNow = g_rightTicks;
    portEXIT_CRITICAL(&g_sensorMux);

    const int64_t dLeft = leftNow - prevLeftTicks_;
    const int64_t dRight = rightNow - prevRightTicks_;
    prevLeftTicks_ = leftNow;
    prevRightTicks_ = rightNow;

    const float newLeftTps = static_cast<float>(dLeft) / dtSec;
    const float newRightTps = static_cast<float>(dRight) / dtSec;

    portENTER_CRITICAL(&g_sensorMux);
    leftTps_ = newLeftTps;
    rightTps_ = newRightTps;
    portEXIT_CRITICAL(&g_sensorMux);
}

float SensorHub::getDistanceCm() const {
    portENTER_CRITICAL(&g_sensorMux);
    const float d = filteredDistanceCm_;
    portEXIT_CRITICAL(&g_sensorMux);
    return d;
}

SensorSnapshot SensorHub::getSnapshot() const {
    SensorSnapshot snap{};
    portENTER_CRITICAL(&g_sensorMux);
    snap.distanceCm = filteredDistanceCm_;
    snap.leftTicks = g_leftTicks;
    snap.rightTicks = g_rightTicks;
    snap.leftTps = leftTps_;
    snap.rightTps = rightTps_;
    portEXIT_CRITICAL(&g_sensorMux);
    return snap;
}

}  // namespace rover
