#pragma once

#include <cstdint>

namespace rover {

enum class CommandMode : uint8_t {
    Discrete = 0,
    Differential = 1,
};

enum class Direction : uint8_t {
    Stop = 0,
    Forward = 1,
    Backward = 2,
    Left = 3,
    Right = 4,
};

struct MotorCommand {
    CommandMode mode = CommandMode::Discrete;
    Direction direction = Direction::Stop;
    uint8_t speed = 0;       // 0..100
    int8_t leftSpeed = 0;    // -100..100
    int8_t rightSpeed = 0;   // -100..100
};

struct MotorPwmOutput {
    int16_t leftPwm = 0;     // -PWM_MAX..+PWM_MAX
    int16_t rightPwm = 0;    // -PWM_MAX..+PWM_MAX
    bool forwardIntent = false;
};

class MotorController {
public:
    MotorController();

    void begin();
    void activeBrake();

    // Maps 0..100% speed onto [PWM_MIN=70, PWM_MAX=153] (0 -> 0).
    static float speedPctToPwm(int speedPct);

    // Computes requested left/right signed PWM with 50 Hz PI straight-line sync.
    MotorPwmOutput computePwm(const MotorCommand& cmd, float leftTps, float rightTps, float dtSec);

    // Applies signed PWM values to L298N H-bridge pins, strictly clamped to PWM_MAX.
    void applyPwm(int16_t leftPwm, int16_t rightPwm);

    void setPidGains(float kp, float ki);
    float getKp() const { return kp_; }
    float getKi() const { return ki_; }

    void resetPi();

private:
    void driveChannel(int pinA, int pinB, uint8_t pwmChannel, int pwmPin, int16_t signedPwm);

    float kp_;
    float ki_;
    float piIntegral_;
    Direction lastDirection_;
    bool initialized_;
};

}  // namespace rover
