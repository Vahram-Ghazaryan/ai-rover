#include "motor_control.h"

#include <Arduino.h>
#include <algorithm>
#include <cmath>

#include "config.h"

namespace rover {

MotorController::MotorController()
    : kp_(config::PID_KP),
      ki_(config::PID_KI),
      piIntegral_(0.0f),
      lastDirection_(Direction::Stop),
      initialized_(false) {}

void MotorController::begin() {
    pinMode(config::MOTOR_IN1_PIN, OUTPUT);
    pinMode(config::MOTOR_IN2_PIN, OUTPUT);
    pinMode(config::MOTOR_IN3_PIN, OUTPUT);
    pinMode(config::MOTOR_IN4_PIN, OUTPUT);

#if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
    ledcAttachChannel(
        config::MOTOR_ENA_PIN,
        config::PWM_FREQUENCY_HZ,
        config::PWM_RESOLUTION_BITS,
        config::PWM_CHANNEL_LEFT);
    ledcAttachChannel(
        config::MOTOR_ENB_PIN,
        config::PWM_FREQUENCY_HZ,
        config::PWM_RESOLUTION_BITS,
        config::PWM_CHANNEL_RIGHT);
#else
    ledcSetup(config::PWM_CHANNEL_LEFT, config::PWM_FREQUENCY_HZ, config::PWM_RESOLUTION_BITS);
    ledcAttachPin(config::MOTOR_ENA_PIN, config::PWM_CHANNEL_LEFT);
    ledcSetup(config::PWM_CHANNEL_RIGHT, config::PWM_FREQUENCY_HZ, config::PWM_RESOLUTION_BITS);
    ledcAttachPin(config::MOTOR_ENB_PIN, config::PWM_CHANNEL_RIGHT);
#endif

    initialized_ = true;
    activeBrake();
}

void MotorController::activeBrake() {
    digitalWrite(config::MOTOR_IN1_PIN, LOW);
    digitalWrite(config::MOTOR_IN2_PIN, LOW);
    digitalWrite(config::MOTOR_IN3_PIN, LOW);
    digitalWrite(config::MOTOR_IN4_PIN, LOW);

    if (initialized_) {
#if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
        ledcWrite(config::MOTOR_ENA_PIN, 0);
        ledcWrite(config::MOTOR_ENB_PIN, 0);
#else
        ledcWrite(config::PWM_CHANNEL_LEFT, 0);
        ledcWrite(config::PWM_CHANNEL_RIGHT, 0);
#endif
    }
    resetPi();
}

void MotorController::resetPi() {
    piIntegral_ = 0.0f;
}

void MotorController::setPidGains(float kp, float ki) {
    kp_ = std::max(0.0f, kp);
    ki_ = std::max(0.0f, ki);
}

float MotorController::speedPctToPwm(int speedPct) {
    if (speedPct <= 0) {
        return 0.0f;
    }
    const int clampedPct = std::min(speedPct, 100);
    const float span = static_cast<float>(config::PWM_MAX - config::PWM_MIN);
    const float pwm = static_cast<float>(config::PWM_MIN) + (static_cast<float>(clampedPct) / 100.0f) * span;
    return std::min(pwm, static_cast<float>(config::PWM_MAX));
}

MotorPwmOutput MotorController::computePwm(
    const MotorCommand& cmd,
    float leftTps,
    float rightTps,
    float dtSec) {
    MotorPwmOutput out{};
    const float pwmMax = static_cast<float>(config::PWM_MAX);

    if (cmd.mode == CommandMode::Differential) {
        piIntegral_ = 0.0f;
        lastDirection_ = Direction::Stop;

        const int ls = std::clamp<int>(cmd.leftSpeed, -100, 100);
        const int rs = std::clamp<int>(cmd.rightSpeed, -100, 100);

        const float pwmL = (ls == 0) ? 0.0f : speedPctToPwm(std::abs(ls)) * (ls > 0 ? 1.0f : -1.0f);
        const float pwmR = (rs == 0) ? 0.0f : speedPctToPwm(std::abs(rs)) * (rs > 0 ? 1.0f : -1.0f);

        out.leftPwm = static_cast<int16_t>(std::lround(std::clamp(pwmL, -pwmMax, pwmMax)));
        out.rightPwm = static_cast<int16_t>(std::lround(std::clamp(pwmR, -pwmMax, pwmMax)));
        out.forwardIntent = ((ls + rs) > 0) && (ls > 0 || rs > 0);
        return out;
    }

    if (cmd.direction != lastDirection_) {
        piIntegral_ = 0.0f;
        lastDirection_ = cmd.direction;
    }

    const float uBase = speedPctToPwm(cmd.speed);
    if (cmd.direction == Direction::Stop || uBase <= 0.0f) {
        piIntegral_ = 0.0f;
        return out;
    }

    if (cmd.direction == Direction::Left) {
        const int16_t mag = static_cast<int16_t>(std::lround(uBase));
        out.leftPwm = -mag;
        out.rightPwm = mag;
        out.forwardIntent = false;
        return out;
    }

    if (cmd.direction == Direction::Right) {
        const int16_t mag = static_cast<int16_t>(std::lround(uBase));
        out.leftPwm = mag;
        out.rightPwm = -mag;
        out.forwardIntent = false;
        return out;
    }

    // Closed-loop PI straight-line wheel sync for forward & backward (TRD §5.5)
    const float error = leftTps - rightTps;
    piIntegral_ = std::clamp(
        piIntegral_ + error * dtSec,
        -config::PID_INTEGRAL_LIMIT,
        config::PID_INTEGRAL_LIMIT);
    const float deltaU = (kp_ * error) + (ki_ * piIntegral_);

    const float pwmLeftMag = std::clamp(uBase - deltaU, 0.0f, pwmMax);
    const float pwmRightMag = std::clamp(uBase + deltaU, 0.0f, pwmMax);

    const int16_t leftMag = static_cast<int16_t>(std::lround(pwmLeftMag));
    const int16_t rightMag = static_cast<int16_t>(std::lround(pwmRightMag));

    if (cmd.direction == Direction::Forward) {
        out.leftPwm = leftMag;
        out.rightPwm = rightMag;
        out.forwardIntent = true;
    } else {
        out.leftPwm = -leftMag;
        out.rightPwm = -rightMag;
        out.forwardIntent = false;
    }
    return out;
}

void MotorController::applyPwm(int16_t leftPwm, int16_t rightPwm) {
    if (!initialized_) {
        return;
    }
    driveChannel(
        config::MOTOR_IN1_PIN,
        config::MOTOR_IN2_PIN,
        config::PWM_CHANNEL_LEFT,
        config::MOTOR_ENA_PIN,
        leftPwm);
    driveChannel(
        config::MOTOR_IN3_PIN,
        config::MOTOR_IN4_PIN,
        config::PWM_CHANNEL_RIGHT,
        config::MOTOR_ENB_PIN,
        rightPwm);
}

void MotorController::driveChannel(
    int pinA,
    int pinB,
    uint8_t pwmChannel,
    int pwmPin,
    int16_t signedPwm) {
    const int16_t maxPwm = static_cast<int16_t>(config::PWM_MAX);
    const int16_t clamped = std::clamp<int16_t>(signedPwm, -maxPwm, maxPwm);

    if (clamped > 0) {
        digitalWrite(pinA, HIGH);
        digitalWrite(pinB, LOW);
    } else if (clamped < 0) {
        digitalWrite(pinA, LOW);
        digitalWrite(pinB, HIGH);
    } else {
        digitalWrite(pinA, LOW);
        digitalWrite(pinB, LOW);
    }

    const uint8_t duty = static_cast<uint8_t>(std::min<int>(std::abs(clamped), config::PWM_MAX));
#if defined(ESP_ARDUINO_VERSION_MAJOR) && ESP_ARDUINO_VERSION_MAJOR >= 3
    ledcWrite(pwmPin, duty);
#else
    (void)pwmPin;
    ledcWrite(pwmChannel, duty);
#endif
}

}  // namespace rover
