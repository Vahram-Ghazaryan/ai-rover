# 4WD AI Vision Rover — Physical Design & Hardware Layout

This document describes the complete physical structure of the **4WD AI Vision Rover**, its 8 core hardware components, their placement across the two-layer chassis, and the electrical wiring architecture.

---

## 1. General Specifications & Dimensions

* **Type:** 4-wheel-drive two-layer AI vision robot (**4WD AI Vision Rover**)
* **Chassis:** **4WD 2-Layer Smart Robot Car Chassis Kit** (double-deck acrylic platform)
* **Steering Mechanism:** Skid-steering (tank-style differential drive via independent speed and direction control of the left 2 and right 2 wheels)
* **Dimensions:** ~25.5 cm (length) × ~15.5 cm (width) × ~12–15 cm (height)
* **Weight:** ~0.8 – 1.1 kg (including 8x AA batteries)

---

## 2. Architecture by 8 Core Components & 5 Subsystems

### 1. Compute Center & Camera (Brain & Vision)
* **ESP32-S3-WROOM-1 (N16R8, Dual Type-C) + OV2640 Camera:** The rover's primary microcontroller featuring **16 MB Flash** and **8 MB PSRAM**. It streams real-time (**20–25 FPS**) video from the **OV2640** camera over Wi-Fi to the **control computer** (where **YOLOv8** performs object detection) and receives movement commands. Thanks to its ample free GPIO pins, it also directly interfaces with the motor driver and all onboard sensors.

### 2. Chassis & Drive System (Body & Mobility)
* **4WD 2-Layer Smart Robot Car Chassis Kit:** A two-layer acrylic platform equipped with **4x DC TT geared motors** (3V–6V), **4 wheels** (with anti-slip rubber tires, ~65 mm diameter), and **4 slotted encoder discs**. Delivers 4-wheel traction with skid-steering maneuverability.
* **L298N Dual H-Bridge Motor Driver:** A high-current dual-channel motor driver that amplifies low-power PWM signals from the ESP32-S3 to independently drive the left pair and right pair of motors in both directions.

### 3. Sensor System (Senses)
* **HC-SR04 Ultrasonic Distance Sensor (with mounting bracket):** Mounted at the front edge of the rover to continuously measure frontal obstacle distance (**2 cm – 400 cm**), preventing collisions even if the camera misses an obstacle.
* **LM393 Optical Speed Sensors (2x):** Mounted on the chassis straddling the slotted wheel encoder discs to count wheel rotations and measure speed (**odometry**), enabling straight-line drift correction and distance measurement.

### 4. Power Supply & Regulation System (Energy)
* **8-Slot AA Battery Holder (12V pack with ON/OFF switch):** The main battery holder housing 8 standard AA (1.5V) cells for a combined **12V** output. Directly powers the L298N motor driver and motors.
* **LM2596 DC-DC Step-Down Buck Converter (with LED display):** Steps down and regulates the 12V battery voltage to a stable **5.0V** to safely power the ESP32-S3 board, camera, and sensors.

### 5. Mounting & Prototyping Accessories (Nervous System)
* **400-Point Breadboard & Dupont Jumper Wires:** Solderless prototyping board and jumper wires used to connect all sensors, the motor driver, power distribution rails (5V, 3.3V, common GND), and the ESP32-S3.

### Subsystem Summary

| Subsystem | Components | Role in the Rover |
| :--- | :--- | :--- |
| **Brain & Vision** | ESP32-S3 (N16R8) + OV2640 Camera | Wi-Fi link, real-time video streaming to the computer (YOLOv8) |
| **Mobility** | 4WD Chassis (4 motors) + L298N Driver | Wheel drive, speed, and direction control |
| **Senses** | HC-SR04 Sensor + 2x LM393 Encoders | Obstacle detection and wheel rotation counting |
| **Power** | 8xAA Holder (12V) + LM2596 (5V Regulator) | Power supply for motors (12V) and electronics (5V/3.3V) |
| **Interconnects** | 400-pt Breadboard + Dupont Wires | Solderless electrical interconnections across all modules |

---

## 3. Component Placement Across the Two-Layer Chassis

The two-layer acrylic chassis cleanly separates the high-current drive components from the logic electronics and vision module:

### Lower Deck (Layer 1 — Drive, Odometry & Power Stage)
1. **4x DC TT Motors & Wheels:** Fastened at the four corners of the lower acrylic plate using T-shaped metal or acrylic brackets.
2. **4x Slotted Encoder Discs:** Press-fitted onto the inner motor shafts (facing the interior of the chassis).
3. **2x LM393 Optical Speed Sensors:** Mounted over a left and right pair of slotted encoder discs (e.g., rear or front pair) so the disc slots spin freely through the optical groove without rubbing.
4. **L298N Motor Driver:** Mounted near the center of the lower deck close to the motor leads:
   * **OUT1 / OUT2 (Channel A):** Left 2 motors wired in parallel.
   * **OUT3 / OUT4 (Channel B):** Right 2 motors wired in parallel.
5. **8-Slot AA Battery Holder (12V, with switch):** Positioned at the rear/center of the lower deck or the rear of the upper deck so the ON/OFF switch remains accessible and battery replacement is convenient.

### Upper Deck (Layer 2 — Compute, Vision, Sensors & Voltage Regulation)
1. **HC-SR04 Ultrasonic Sensor (with bracket):** Mounted at the very front edge of the upper plate facing straight ahead for unobstructed range measurement (2–400 cm).
2. **400-Point Breadboard:** Adhered to the center of the upper deck. Hosts the **ESP32-S3-WROOM-1** (either plugged in directly or connected via Dupont wires if the board spans wide) and distributes the **5V**, **3.3V**, and common **GND** rails.
3. **ESP32-S3 + OV2640 Camera:** Positioned facing forward (slightly elevated above the HC-SR04 to ensure a clear, unobstructed field of view).
4. **LM2596 DC-DC Step-Down Converter (with LED display):** Mounted toward the rear of the upper deck so the regulated **5.0V** readout on the LED display is always visible.

---

## 4. Wiring Logic

```text
[ 8-Slot AA Battery Holder (12V, ON/OFF Switch) ]
   |
   |-- (12V / GND) -----> [ L298N Motor Driver ]
   |                          |-- OUT1/OUT2 ---> (Left DC TT Motors x2)
   |                          |-- OUT3/OUT4 ---> (Right DC TT Motors x2)
   |
   |-- (12V IN+/IN-) ---> [ LM2596 Step-Down (LED Display -> 5.0V) ]
                              |
                              |-- (5.0V OUT+/OUT-) ---> [ 400-pt Breadboard (5V & Common GND) ]
                                                            |
                                                            |-- (5V) ---> [ ESP32-S3-WROOM-1 (5V/VIN) + OV2640 ]
                                                            |-- (5V) ---> [ HC-SR04 (VCC) ]
                                                            |-- (3.3V from ESP32-S3) ---> [ 2x LM393 (VCC) ]
```

### Control & Data Signals (Dupont Wiring)
* **Common Ground (Common GND):** L298N `GND`, LM2596 `OUT-`, ESP32-S3 `GND`, and all sensor `GND` pins must be tied together on the Breadboard's common `GND` rail.
* **ESP32-S3 → L298N:** 6 control lines — `ENA` (Left PWM), `IN1`, `IN2`, `IN3`, `IN4`, `ENB` (Right PWM). *(Note: Do **not** connect the L298N onboard 5V terminal to the LM2596 5V rail to avoid conflict between the two voltage regulators.)*
* **HC-SR04 ↔ ESP32-S3:** `TRIG` (output from ESP32-S3) and `ECHO` (input to ESP32-S3; because the HC-SR04 operates at 5V, passing `ECHO` through a simple resistor voltage divider is recommended to step the 5V pulse down to a safe 3.3V logic level for the ESP32-S3).
* **2x LM393 → ESP32-S3:** Powering the LM393 modules from the ESP32-S3 `3.3V` pin ensures their digital outputs (`DO_LEFT`, `DO_RIGHT`) operate natively at 3.3V and connect safely to ESP32-S3 GPIOs.
* **ESP32-S3 ↔ Computer:** Bidirectional wireless link over Wi-Fi (2.4 GHz) for streaming 20–25 FPS video and receiving **YOLOv8**-driven navigation commands.

---

## 5. Weight Distribution & Critical Operating Guidelines

1. **Weight Balance:** The **8xAA battery pack** is the heaviest component (~200–250 g). Place it along the longitudinal centerline of the chassis so weight is distributed evenly across all 4 wheels, ensuring smooth and predictable skid-steering turns.
2. **Pre-Calibrating the LM2596 (IMPORTANT):** Before connecting the ESP32-S3 or any sensors to the Breadboard, connect only the battery pack to the LM2596 input and adjust its trim potentiometer with a screwdriver until the LED display reads an exact **5.0V**. Only connect the ESP32-S3 afterward.
3. **DC TT Motor Voltage Limiting (PWM):** Because the battery pack supplies 12V (delivering ~10V to the motors after the ~2V drop across the L298N) while the TT motors are rated for **3V–6V**, cap the maximum PWM duty cycle in the ESP32-S3 firmware to **50%–60%** to prevent motor overheating and maintain controllable speed.
