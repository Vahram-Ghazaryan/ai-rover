#include "safety.h"

#include "config.h"

namespace rover {

SafetyMonitor::SafetyMonitor()
    : lastActivityMs_(0),
      watchdogTriggered_(true),
      emergencyStop_(false) {}

void SafetyMonitor::recordActivity(uint32_t nowMs) {
    lastActivityMs_ = nowMs;
    watchdogTriggered_ = false;
}

SafetyOverride SafetyMonitor::evaluate(uint32_t nowMs, float distanceCm, bool forwardIntent) {
    // 1. 500 ms connection watchdog (TRD §5.5.1)
    if ((nowMs - lastActivityMs_) > config::WATCHDOG_TIMEOUT_MS) {
        watchdogTriggered_ = true;
        emergencyStop_ = false;
        return SafetyOverride::WatchdogStop;
    }

    // 2. HC-SR04 < 15.0 cm forward collision reflex (TRD §5.5.2)
    // Blocks forward motion while permitting backward, left, right, and stop escape.
    if (distanceCm > config::SONAR_MIN_VALID_CM &&
        distanceCm < config::EMERGENCY_STOP_CM &&
        forwardIntent) {
        emergencyStop_ = true;
        return SafetyOverride::CollisionBrake;
    }

    emergencyStop_ = false;
    return SafetyOverride::None;
}

}  // namespace rover
