# AI-Assisted Rover (4WD AI Vision Rover)

## 1. Project Description

The goal of this project is to build a compact four-wheel-drive (**4WD AI Vision Rover**) exploration robot capable of inspecting its surrounding environment using an onboard camera and sensors, and transmitting the captured data in real time over Wi-Fi to an external computer.

The computer acts as a central control station running Computer Vision and Machine Learning models (**YOLOv8**). The AI system analyzes the incoming video stream (20–25 FPS) and sensor telemetry, then generates control commands and sends them back to the rover.

The rover does not perform heavy AI computations onboard; its primary responsibilities are:

- Capturing the surrounding environment (via the **OV2640** camera) and streaming video (20–25 FPS)
- Performing local sensor measurements: obstacle distance detection (**HC-SR04**) and traveled distance/speed tracking (**2x LM393** optical encoders)
- Executing emergency braking when close-range obstacles are detected (even if the camera misses the obstacle)
- Controlling all 4 motors (via the **L298N** driver) based on received commands

---

# 2. Objectives

The system must be able to:

1. Capture real-time video frames from the **OV2640** camera (20–25 FPS).
2. Stream the video feed and sensor telemetry over Wi-Fi to the control computer.
3. Analyze the environment and detect objects in real time using **YOLOv8**.
4. Fuse visual detections with **HC-SR04** ultrasonic distance measurements and **LM393** wheel odometry data.
5. Determine the optimal movement direction and speed.
6. Transmit the corresponding control command to the **ESP32-S3** microcontroller.
7. Avoid obstacles and maintain straight-line motion with the help of odometry.
8. Reach a designated target destination.

---

# 3. System Architecture

## Overall Structure

```text
OV2640 Camera + HC-SR04 Ultrasonic + 2x LM393 Encoders
                         ↓
       ESP32-S3-WROOM-1 (N16R8, 16MB Flash / 8MB PSRAM)
                         ↓
                   Wi-Fi (2.4 GHz)
                         ↓
          AI Control Station (Computer — YOLOv8)
                         ↓
               Navigation Algorithm
                         ↓
             Control Commands (Wi-Fi)
                         ↓
      ESP32-S3 (PWM) → L298N Driver → 4x DC TT Motors (4WD)
```

---

# 4. Hardware Architecture

The **4WD AI Vision Rover** consists of **8 core hardware components** organized into 5 subsystems:

### 1. Compute Center & Camera (Brain & Vision)
- **ESP32-S3-WROOM-1 (N16R8, Dual Type-C) + OV2640 Camera:** The main microcontroller of the rover, equipped with **16 MB Flash** and **8 MB PSRAM**. It provides enough free GPIO pins (eliminating the need for a secondary Arduino controller), streams real-time (**20–25 FPS**) video from the **OV2640** camera over Wi-Fi to the control computer, reads sensor inputs, and receives movement commands.

### 2. Chassis & Drive System (Body & Mobility)
- **4WD 2-Layer Smart Robot Car Chassis Kit:** A two-layer acrylic platform equipped with **4x DC TT geared motors** (3V–6V), **4 wheels**, and **4 slotted encoder discs**. Provides 4-wheel traction with skid-steering turns.
- **L298N Dual H-Bridge Motor Driver:** A high-current dual-channel motor driver. Converts low-current PWM control signals from the ESP32-S3 into high-power motor drive outputs, independently controlling the rotation direction and speed of the left 2 and right 2 wheels.

### 3. Sensor System (Senses)
- **HC-SR04 Ultrasonic Distance Sensor (with mounting bracket):** Mounted at the front of the rover to continuously measure the distance to obstacles ahead (**2 cm – 400 cm**), preventing collisions even if the camera fails to detect an obstacle.
- **LM393 Optical Speed Sensors (2x):** Mounted on the chassis over the slotted wheel encoder discs to count wheel rotations and measure speed (**odometry**), helping the rover maintain straight-line travel and estimate distance traveled.

### 4. Power Supply & Regulation System (Energy)
- **8-Slot AA Battery Holder (12V pack with ON/OFF switch):** The main battery pack holding 8 standard AA (1.5V) batteries, providing **12V** total voltage. Directly powers the L298N motor driver and DC motors.
- **LM2596 DC-DC Step-Down Buck Converter (with LED display):** Steps down and regulates the 12V battery voltage to an exact **5.0V** to safely and reliably power the ESP32-S3 board, camera, and sensors.

### 5. Mounting & Prototyping Accessories (Nervous System)
- **400-Point Breadboard & Dupont Jumper Wires:** Solderless prototyping board and jumper cables used to interconnect all sensors, the motor driver, power rails (5V, 3.3V, common GND), and the ESP32-S3.

### Subsystem Summary

| Subsystem | Components | Role in the Rover |
| :--- | :--- | :--- |
| **Brain & Vision** | ESP32-S3 (N16R8) + OV2640 Camera | Wi-Fi connectivity, real-time video streaming (20–25 FPS) to the computer (YOLOv8) |
| **Mobility** | 4WD Chassis (4 motors) + L298N Driver | Wheel rotation, speed, and direction control (skid-steering) |
| **Senses** | HC-SR04 Sensor + 2x LM393 Encoders | Obstacle detection (2–400 cm) and wheel rotation counting (odometry) |
| **Power** | 8xAA Holder (12V) + LM2596 (5V Regulator) | Power delivery for motors (12V) and logic/electronics (5V/3.3V) |
| **Interconnects** | 400-pt Breadboard + Dupont Wires | Solderless electrical wiring across all modules |

---

# 5. AI Control Station

The AI system runs on an external **computer**.

## Software Stack

### Operating System

Cross-platform (any modern OS with GPU or CPU acceleration support)

### Programming Language

Python

### Libraries & Stack

- **OpenCV (cv2)** — image and video stream processing
- **NumPy** — matrix and numerical computations
- **PyTorch** — deep learning models (CNN, RL)
- **Ultralytics YOLOv8** — fast real-time object detection
- **Stable-Baselines3** — Reinforcement Learning algorithms (PPO, DQN)
- **FastAPI + WebSockets** — low-latency HTTP API and bidirectional communication with ESP32-S3
- **PostgreSQL + SQLAlchemy (Async)** — native relational database for sessions, telemetry history, safety events, model registry, and system settings
- **Next.js (React + TypeScript + Tailwind CSS)** — browser-based Mission Control Web Dashboard

---

# 6. Image & Sensor Processing Pipeline

## Step 1

The ESP32-S3 captures video frames from the **OV2640** camera (**20–25 FPS**, e.g., VGA 640x480 or QVGA/HVGA, backed by 8 MB PSRAM) while simultaneously reading **HC-SR04** distance values and **LM393** encoder pulses.

## Step 2

The video stream and sensor telemetry are transmitted over Wi-Fi to the **control computer**.

## Step 3

Object Detection & Segmentation are executed on the computer.
Model used: **YOLOv8** (e.g., **YOLOv8n** or **YOLOv8s**), delivering real-time inference performance.

Detectable objects (Custom classes or COCO dataset):

- Rock / Obstacle
- Tree / Plant
- Person
- Wall / Door
- Hole / Crater (can utilize **YOLOv8n-seg** or depth estimation)
- Other obstacles

## Step 4

A hazard zone map is built by combining **YOLOv8** visual detections with physical distance readings from the **HC-SR04** ultrasonic sensor (2–400 cm).

## Step 5

A safe heading is computed and motor speeds are adjusted using wheel odometry feedback from the **2x LM393** optical encoders.

## Step 6

A movement command is generated and sent to the ESP32-S3. *(If the HC-SR04 detects a critically close obstacle, e.g., `< 15 cm`, the ESP32-S3 immediately halts the motors locally regardless of Wi-Fi latency.)*

---

# 7. Navigation Module

Inputs:

- Camera Frame (OV2640, 20–25 FPS)
- Detected Objects (YOLOv8 bounding boxes / classes)
- Ultrasonic Distance (HC-SR04, in cm)
- Wheel Odometry (2x LM393 — left/right wheel ticks and speed)

Outputs:

- Direction (or independent left/right channel PWM speeds)
- Speed

Supported directions:

- Forward
- Backward
- Left (Skid-steer turn)
- Right (Skid-steer turn)
- Stop

---

# 8. Command Structure

Commands are transmitted in JSON format.

Example:

```json
{
    "direction": "forward",
    "speed": 60
}
```

or

```json
{
    "direction": "left",
    "speed": 30
}
```

Sensor telemetry example (ESP32-S3 → Computer):

```json
{
    "distance_cm": 42.5,
    "left_ticks": 128,
    "right_ticks": 130
}
```

---

# 9. AI Models

## Phase 1

Rule-Based Navigation (Computer Vision + Ultrasonic Fusion)

Models and sensors used:
- **YOLOv8 (YOLOv8n / YOLOv8s)** — fast obstacle detection and bounding box extraction.
- **HC-SR04 Ultrasonic Sensor** — accurate physical distance measurement to frontal obstacles (2–400 cm).
- **MiDaS (v2.1 Small)** *(optional)* — monocular depth estimation for evaluating depth in peripheral regions of the camera frame.
- **2x LM393 Encoders** — PID or proportional closed-loop correction to maintain straight-line motion.

Once objects are detected and distances are measured, predefined navigation rules are applied:
- If `HC-SR04 < 20 cm` or an obstacle is centered and close → `Stop & Backup`
- If an obstacle is on the left → `Turn Right`
- If an obstacle is on the right → `Turn Left`

---

## Phase 2

End-to-End CNN Navigation Model (Behavioral Cloning)

Backbone models:
- **MobileNetV3 (Small/Large)** or **EfficientNet-B0** — lightweight architectures offering fast inference on the computer.
- **ResNet-18** — alternative backbone for richer visual feature extraction.

Model input:
- Preprocessed camera image (e.g., 224x224) + HC-SR04 distance + LM393 wheel speed readings

Model output (Regression / Classification):
- Direction (Steering) + Speed (Throttle)

The model learns from human-driven demonstrations (Supervised Learning) by mapping synchronized camera frames and sensor readings to operator control commands.

---

## Phase 3

Reinforcement Learning (RL)

Algorithms and libraries:
- **PPO (Proximal Policy Optimization)** — from Stable-Baselines3, widely used as a stable RL algorithm in robotics.
- **DQN (Deep Q-Network)** — suited for discrete action spaces.

State:
- Camera Frame (feature extraction via CNN or YOLOv8 embeddings)
- **HC-SR04** ultrasonic distance
- **2x LM393** odometry readings (wheel speed and traveled distance)

Actions:
- Forward
- Left
- Right
- Stop

Reward structure:
- `+100` Goal Reached
- `-50` Collision (detected via HC-SR04 threshold or encoder stall)
- `-1` Time penalty / Energy consumption (encourages finding the shortest path)

---

# 10. Communication Protocol

**WebSocket**

Advantages:
- Low latency
- Full-duplex real-time communication (video/telemetry streaming and control commands)

---

# 11. Development Stages

## Stage 1

Manual Control & Sensors Bring-up

- Power verification (8xAA 12V → calibrate LM2596 output to exact **5.0V**)
- Motor control (ESP32-S3 PWM → L298N → 4x DC TT Motors)
- **HC-SR04** distance measurement and local emergency stop logic
- **2x LM393** optical encoder integration (interrupt-based tick counting and straight-line stabilization)
- Wi-Fi communication (WebSocket / HTTP) and manual remote control dashboard on the computer

## Stage 2

Video Streaming

- Real-time video streaming pipeline: **OV2640** camera → ESP32-S3 → Computer (**20–25 FPS**)

## Stage 3

Object Detection & Sensor Fusion

- **YOLOv8** integration on the computer for obstacle and target recognition
- Sensor fusion combining visual detections with **HC-SR04** distance measurements

## Stage 4

Autonomous Obstacle Avoidance

- Rule-Based AI navigation built on YOLOv8 detections, HC-SR04 range data, and LM393 odometry

## Stage 5

Terrain Classification & Behavioral Cloning

- Training **MobileNetV3 / EfficientNet-B0** models on human driving demonstrations
- Terrain classification and adaptive speed control

## Stage 6

Odometry Mapping & Path Planning

- Local mapping using **2x LM393** wheel odometry and visual feedback
- Path planning with **A\*** or **Dijkstra** algorithms

## Stage 7

Reinforcement Learning

- Training autonomous navigation policies with **PPO / DQN** in a simulation environment and transferring them to the physical 4WD rover (Sim2Real)

---

# 12. Expected Results

The final system will:

- Receive a real-time 20–25 FPS video stream from the **ESP32-S3 + OV2640**
- Detect obstacles and objects on the **computer** using **YOLOv8**
- Maintain safe clearance and prevent collisions using the **HC-SR04** ultrasonic sensor
- Measure traveled distance and maintain a straight trajectory using **2x LM393** optical encoders
- Select safe paths and control the speed and direction of all 4 wheels via the **L298N** driver
- Perform semi-autonomous and fully autonomous navigation

---

# 13. Future Improvements

- **Upgrade to rechargeable Li-Ion / LiPo battery pack** (with BMS protection for longer runtime compared to AA batteries)
- **Add an IMU sensor (MPU6050 / BNO055)** — gyroscope and accelerometer for accurate heading/turn-angle estimation alongside LM393 wheel odometry
- **LiDAR integration** (RPLidar A1/A2) and **SLAM Mapping**
- **Outdoor all-terrain chassis** (e.g., 6WD Rocker-Bogie suspension platform for rough rocky terrain)
- **On-Edge AI Processing** (Raspberry Pi 5 or Jetson Orin Nano to run AI models directly onboard without an external computer)
- **Large Language Model Agent** — understanding and executing natural-language voice or text instructions
