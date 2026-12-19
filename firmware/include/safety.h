#pragma once

#include <cstdint>

namespace rover {

enum class SafetyOverride : uint8_t {
    None = 0,
    WatchdogStop = 1,
    CollisionBrake = 2,
};

class SafetyMonitor {
public:
    SafetyMonitor();

    void recordActivity(uint32_t nowMs);
    SafetyOverride evaluate(uint32_t nowMs, float distanceCm, bool forwardIntent);

    bool isWatchdogTriggered() const { return watchdogTriggered_; }
    bool isEmergencyStop() const { return emergencyStop_; }

private:
    uint32_t lastActivityMs_;
    bool watchdogTriggered_;
    bool emergencyStop_;
};

}  // namespace rover
