#pragma once

#include <cstdint>
#include <esp_attr.h>

namespace rover {

struct SensorSnapshot {
    float distanceCm = 400.0f;
    int64_t leftTicks = 0;
    int64_t rightTicks = 0;
    float leftTps = 0.0f;
    float rightTps = 0.0f;
};

class SensorHub {
public:
    SensorHub();

    void begin();

    // Non-blocking 15 Hz HC-SR04 trigger pulse + median filter update.
    void triggerUltrasonic();

    // Called at 50 Hz (Core 1) to compute left/right ticks per second.
    void updateEncoderSpeeds(float dtSec);

    SensorSnapshot getSnapshot() const;
    float getDistanceCm() const;

private:
    static void IRAM_ATTR onEchoChange();
    static void IRAM_ATTR onLeftEncoderRise();
    static void IRAM_ATTR onRightEncoderRise();

    static float median3(float a, float b, float c);

    float medianBuf_[3];
    uint8_t medianIdx_;
    float filteredDistanceCm_;

    int64_t prevLeftTicks_;
    int64_t prevRightTicks_;
    float leftTps_;
    float rightTps_;
};

}  // namespace rover
