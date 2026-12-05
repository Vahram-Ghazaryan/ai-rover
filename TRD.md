# Technical Requirements Document (TRD) — 4WD AI Vision Rover

## 1. Document Overview

### 1.1 Purpose
This Technical Requirements Document (TRD) defines the complete software, firmware, hardware-interface, networking, and AI pipeline specifications for the **4WD AI Vision Rover**. It translates the functional goals in `FRD.md` and physical architecture in `rover_design.md` into an actionable engineering blueprint.

### 1.2 Core Design Decisions
| Domain | Selected Technology / Approach |
| :--- | :--- |
| **Microcontroller & Camera** | ESP32-S3-WROOM-1 (N16R8: 16 MB Flash, 8 MB Octal PSRAM) + OV2640 |
| **Firmware Framework** | PlatformIO + Arduino Framework (C++17) on FreeRTOS (Dual-Core) |
| **Rover ↔ Computer Transport** | Dual-channel: Dedicated HTTP MJPEG Video Stream (`:81`) + Dedicated WebSocket (`:80/ws`) for JSON Commands & Telemetry |
| **Wi-Fi Topology** | Station Mode (`STA`) with automatic Fallback SoftAP (`AP`) + mDNS (`rover.local`) |
| **Onboard Safety & Control** | Wi-Fi Watchdog (`> 500 ms` auto-stop), HC-SR04 Emergency Stop (`< 15 cm`), LM393 Closed-Loop PID Straight-Line Balancing |
| **Control Station Backend** | Python 3.11+, FastAPI, AsyncIO, OpenCV, PyTorch, Ultralytics YOLOv8 |
| **Database & Storage** | Native **PostgreSQL** (no Docker) via SQLAlchemy 2.0 Async (`asyncpg`) + Alembic; **Filesystem** for JPEG frames & model weights |
| **Operator Interface (Frontend)** | **Next.js** (App Router, React, TypeScript, Tailwind CSS, Zustand) — 3-page Mission Control Web App |
| **AI Architecture** | Modular Strategy Pattern (`Manual` + `Phase 1: YOLOv8 + HC-SR04 Rule-Based` + Dataset Recorder + `Phase 2 CNN` / `Phase 3 RL` adapters) |
| **Repository Layout** | Monorepo (`firmware/`, `backend/`, `frontend/`, `ml/`, `docs/`) |

### 1.3 Key Performance Requirements (SLAs)
- **Video Frame Rate:** `20–25 FPS` sustained at `QVGA (320x240)` or `VGA (640x480)` JPEG.
- **Command Round-Trip Latency:** `< 50 ms` over local Wi-Fi (`WebSocket`).
- **Telemetry Update Rate:** `20 Hz` (`50 ms` interval) from ESP32-S3 to Backend.
- **Connection Loss Failsafe:** Motors halt within `<= 500 ms` of lost heartbeat/command.
- **Collision Reflex Latency:** Local motor halt within `<= 30 ms` of `HC-SR04 < 15 cm` detection (independent of Wi-Fi).
- **Motor Voltage Protection:** Software PWM duty cap at `60%` (`153 / 255`) to keep effective voltage within safe limits for 3V–6V DC TT motors powered from a 12V battery pack via L298N.

---

## 2. System Architecture

```mermaid
flowchart LR
    subgraph Rover["4WD Rover (ESP32-S3 N16R8)"]
        CAM["OV2640 Camera"] --> C0["Core 0: Network & Stream"]
        SR04["HC-SR04 Ultrasonic"] --> C1["Core 1: 50Hz Control & Safety"]
        ENC["2x LM393 Encoders"] --> C1
        C1 --> L298N["L298N Driver (PWM <= 60%)"]
        L298N --> MOT["4x DC TT Motors"]
        C0 <-->|"Lock-free Queue / Atomics"| C1
    end

    subgraph PC["Control Station Computer"]
        FG["Async Frame Grabber"]
        WS_CLI["Rover WebSocket Client"]
        YOLO["YOLOv8 Detector (GPU/CPU)"]
        POL["Modular Navigation Policy\n(Manual | Rule-Based | CNN | RL)"]
        REC["Dataset Recorder\n(Filesystem JPEG + JSONL)"]
        DB[("PostgreSQL (Native)\n5-Table Schema")]
        API["FastAPI + Dashboard WS (:8000)"]
    end

    subgraph UI["Next.js Mission Control (:3000)"]
        VIEW["/ Live Cockpit"]
        SESS["/sessions History & Datasets"]
        SETT["/settings & AI Models"]
    end

    C0 -->|"HTTP MJPEG :81/stream (20-25 FPS)"| FG
    C0 <-->|"WebSocket :80/ws (JSON Cmd & Telemetry)"| WS_CLI
    FG --> YOLO
    YOLO --> POL
    WS_CLI --> POL
    POL --> WS_CLI
    FG --> REC
    WS_CLI --> REC
    POL --> REC
    WS_CLI --> DB
    POL --> DB
    API <--> DB
    API <-->|"REST + MJPEG + WS :8000"| UI
    YOLO --> API
    WS_CLI --> API
    VIEW --> POL
```

---

## 3. Monorepo Directory Structure

```text
AI-Assisted_mars_rover/
├── docs/                           # Project documentation (or root links)
│   ├── FRD.md                      # Functional Requirements Document
│   ├── rover_design.md             # Physical Design & Wiring Layout
│   └── TRD.md                      # Technical Requirements Document
├── firmware/                       # PlatformIO ESP32-S3 Firmware (C++)
│   ├── platformio.ini              # Board, PSRAM, build flags, dependencies
│   ├── include/
│   │   ├── config.h                # Pinout, Wi-Fi, PID, safety constants
│   │   ├── camera_stream.h         # OV2640 init & MJPEG HTTP server (:81)
│   │   ├── ws_comms.h              # Async WebSocket command/telemetry (:80)
│   │   ├── motor_control.h         # L298N PWM driver + PID wheel sync
│   │   ├── sensors.h               # HC-SR04 state machine + LM393 ISRs
│   │   └── safety.h                # Watchdog & collision override logic
│   └── src/
│       ├── main.cpp                # Dual-core FreeRTOS task orchestration
│       ├── camera_stream.cpp
│       ├── ws_comms.cpp
│       ├── motor_control.cpp
│       ├── sensors.cpp
│       └── safety.cpp
├── backend/                        # Python FastAPI Control Station
│   ├── pyproject.toml              # Python dependencies (uv / pip)
│   ├── alembic.ini                 # Database migration configuration
│   ├── alembic/                    # Schema migrations for native PostgreSQL
│   ├── config.yaml                 # Runtime defaults (IPs, thresholds, model)
│   └── app/
│       ├── main.py                 # FastAPI app & lifecycle startup
│       ├── core/
│       │   ├── config.py           # Pydantic settings & DATABASE_URL loader
│       │   └── state.py            # Shared thread/task-safe rover state
│       ├── db/
│       │   ├── engine.py           # SQLAlchemy 2.0 AsyncEngine (asyncpg)
│       │   ├── models.py           # ORM models (5-table PostgreSQL schema)
│       │   └── repositories.py     # Async CRUD & batched telemetry writer
│       ├── comms/
│       │   ├── video_receiver.py   # Async MJPEG frame reader (latest-frame buffer)
│       │   └── rover_ws.py         # Reconnecting WebSocket client + 10Hz heartbeat
│       ├── vision/
│       │   └── detector.py         # Ultralytics YOLOv8 wrapper + frame annotator
│       ├── navigation/
│       │   ├── base.py             # BaseNavigationPolicy abstract interface
│       │   ├── manager.py          # Active mode switcher & safety arbiter
│       │   ├── manual_policy.py    # Operator WASD / joystick control
│       │   ├── rule_policy.py      # Phase 1: YOLOv8 + HC-SR04 obstacle avoidance
│       │   ├── cnn_policy.py       # Phase 2 adapter: Behavioral Cloning inference
│       │   └── rl_policy.py        # Phase 3 adapter: SB3 PPO/DQN inference
│       ├── recorder/
│       │   └── dataset_logger.py   # Synced JPEG + JSONL telemetry/action recorder
│       └── api/
│           ├── routes_sessions.py  # Sessions, telemetry replay & dataset endpoints
│           ├── routes_models.py    # AI model registry & active weights switcher
│           ├── routes_settings.py  # Persistent system settings CRUD + hot-reload
│           └── dashboard_ws.py     # Browser WebSocket + annotated MJPEG endpoint
├── frontend/                       # Next.js Mission Control Web App (TS + Tailwind)
│   ├── package.json
│   ├── next.config.ts
│   └── src/
│       ├── app/
│       │   ├── layout.tsx          # Persistent top nav & global E-Stop shortcut
│       │   ├── page.tsx            # 1) Live Cockpit (zero-scroll mission control)
│       │   ├── sessions/
│       │   │   └── page.tsx        # 2) Sessions, Telemetry Charts & Datasets
│       │   └── settings/
│       │       └── page.tsx        # 3) System Settings & AI Models Registry
│       ├── components/
│       │   ├── cockpit/
│       │   │   ├── VideoViewport.tsx   # Live MJPEG + YOLO/sector HUD toggles
│       │   │   ├── TelemetryStrip.tsx  # HC-SR04 radar, wheel sync chart, RSSI
│       │   │   ├── ControlSidebar.tsx  # Mode selector, WASD pad, speed slider
│       │   │   └── RecorderCard.tsx    # Dataset REC controls & sample counter
│       │   ├── sessions/
│       │   │   ├── SessionTable.tsx    # Mission runs list & stats
│       │   │   └── TelemetryReplay.tsx # Recharts historical sensor plots
│       │   └── settings/
│       │       ├── TuningForm.tsx      # PID, sonar & vision threshold editor
│       │       └── ModelRegistry.tsx   # Register & activate YOLO/CNN/RL weights
│       ├── store/
│       │   └── useRoverStore.ts    # Zustand store for 20Hz WS telemetry updates
│       └── hooks/
│           ├── useDashboardSocket.ts
│           └── useKeyboardDrive.ts # WASD keydown/keyup + Spacebar E-Stop
└── ml/                             # Offline Model Training & Evaluation
    ├── datasets/                   # Recorded driving sessions (gitignored)
    ├── weights/                    # YOLOv8, CNN, and RL checkpoints
    ├── phase2_cnn/
    │   ├── train_bc.py             # MobileNetV3 / EfficientNet-B0 training script
    │   └── dataset.py              # PyTorch Dataset loader
    └── phase3_rl/
        ├── rover_env.py            # Gymnasium custom environment
        └── train_rl.py             # Stable-Baselines3 PPO / DQN training
```

---

## 4. Hardware Pinout & Electrical Interface Specification

### 4.1 Reserved Pins on ESP32-S3-WROOM-1 (N16R8)
> **Critical Hardware Constraint:** On the **N16R8** module (8 MB Octal PSRAM), **GPIO 35, 36, and 37** are internally connected to Octal SPI PSRAM/Flash and **must never be used**. Strapping pins (**GPIO 0, 3, 45, 46**) and USB D-/D+ (**GPIO 19, 20**) are also avoided for external peripherals.

### 4.2 Standard OV2640 Camera Pin Mapping (ESP32-S3-CAM)
| Camera Signal | ESP32-S3 GPIO | Camera Signal | ESP32-S3 GPIO |
| :--- | :--- | :--- | :--- |
| `XCLK` | GPIO 15 | `Y5` | GPIO 10 |
| `SIOD (SDA)` | GPIO 4 | `Y4` | GPIO 8 |
| `SIOC (SCL)` | GPIO 5 | `Y3` | GPIO 9 |
| `Y9` | GPIO 16 | `Y2` | GPIO 11 |
| `Y8` | GPIO 17 | `VSYNC` | GPIO 6 |
| `Y7` | GPIO 18 | `HREF` | GPIO 7 |
| `Y6` | GPIO 12 | `PCLK` | GPIO 13 |

*(Note: If a specific ESP32-S3 camera carrier board variant uses an alternate silkscreen mapping, only `config.h` needs to be updated.)*

### 4.3 Peripheral GPIO Allocation Table
All peripheral pins below are 100% conflict-free with both the OV2640 camera bus and Octal PSRAM:

| Subsystem | Module Pin | ESP32-S3 GPIO | Direction / Mode | Notes |
| :--- | :--- | :--- | :--- | :--- |
| **L298N Left PWM** | `ENA` | **GPIO 1** | Output (LEDC PWM Ch 0, 1 kHz, 8-bit) | Controls speed of Left 2 motors |
| **L298N Left Dir 1** | `IN1` | **GPIO 2** | Digital Output | Left H-Bridge direction A |
| **L298N Left Dir 2** | `IN2` | **GPIO 42** | Digital Output | Left H-Bridge direction B |
| **L298N Right Dir 1** | `IN3` | **GPIO 41** | Digital Output | Right H-Bridge direction A |
| **L298N Right Dir 2** | `IN4` | **GPIO 40** | Digital Output | Right H-Bridge direction B |
| **L298N Right PWM** | `ENB` | **GPIO 39** | Output (LEDC PWM Ch 1, 1 kHz, 8-bit) | Controls speed of Right 2 motors |
| **HC-SR04 Trigger** | `TRIG` | **GPIO 14** | Digital Output | 10 µs trigger pulse |
| **HC-SR04 Echo** | `ECHO` | **GPIO 21** | Digital Input (Interrupt) | **Via 1kΩ / 2kΩ voltage divider (5V → 3.3V)** |
| **LM393 Left Encoder** | `DO` | **GPIO 47** | Input (`RISING` Interrupt / PCNT) | Powered from `3.3V`; 20 slots/rev |
| **LM393 Right Encoder** | `DO` | **GPIO 48** | Input (`RISING` Interrupt / PCNT) | Powered from `3.3V`; 20 slots/rev |

### 4.4 Electrical Interface Rules
1. **Voltage Regulation:** Set `LM2596` output to **`5.00V ± 0.05V`** via its onboard LED voltmeter *prior* to connecting the ESP32-S3 `5V/VIN` rail.
2. **Regulator Isolation:** Keep the L298N `5V` terminal disconnected from the Breadboard `5V` rail. Share **Common GND** across Battery `-`, L298N `GND`, LM2596 `OUT-`, ESP32-S3 `GND`, HC-SR04 `GND`, and both LM393 `GND` pins.
3. **3.3V GPIO Protection:** ESP32-S3 GPIOs are **not 5V-tolerant**:
   - Power `HC-SR04 VCC` with `5V`, and wire `ECHO` through a `1 kΩ` (series) + `2 kΩ` (to GND) resistor divider (`5.0V * 2/3 = 3.33V`).
   - Power both `LM393` optical sensors from ESP32-S3 `3.3V` so `DO` outputs `3.3V` logic directly.

---

## 5. Embedded Firmware Specification (`firmware/`)

### 5.1 PlatformIO Configuration (`platformio.ini`)
```ini
[env:esp32-s3-devkitc-1]
platform = espressif32
board = esp32-s3-devkitc-1
framework = arduino
board_build.arduino.memory_type = qio_opi
board_build.f_flash = 80000000L
board_build.flash_mode = qio
board_upload.flash_size = 16MB
build_flags =
    -DBOARD_HAS_PSRAM
    -DCORE_DEBUG_LEVEL=1
monitor_speed = 115200
lib_deps =
    espressif/esp32-camera @ ^2.0.4
    mathieucarbou/ESPAsyncWebServer @ ^3.3.22
    bblanchon/ArduinoJson @ ^7.2.0
```

### 5.2 Dual-Core FreeRTOS Task Architecture
To guarantee that JPEG compression and Wi-Fi traffic never delay motor control or collision braking, tasks are pinned across the ESP32-S3's two Xtensa LX7 cores:

| Task Name | Core | Priority | Frequency | Responsibility |
| :--- | :--- | :--- | :--- | :--- |
| `WiFiAndWsTask` | **Core 0** | 2 | Event-driven + `20 Hz` telemetry | Wi-Fi STA/AP management, mDNS (`rover.local`), AsyncWebServer + WebSocket (`:80/ws`) |
| `CameraStreamTask` | **Core 0** | 1 | `20–25 FPS` | Reads PSRAM framebuffers (`CAMERA_GRAB_LATEST`) and serves multipart MJPEG on `:81/stream` |
| `ControlAndSafetyTask` | **Core 1** | 4 (Highest) | `50 Hz` (`20 ms` deterministic period) | Evaluates Watchdog & HC-SR04 E-Stop, computes encoder RPM & PID trim, updates L298N PWM |
| `UltrasonicTask` | **Core 1** | 3 | `15 Hz` (`66 ms` period) | Triggers HC-SR04 `10 µs` pulse; hardware ISR captures echo pulse duration non-blockingly |

### 5.3 Wi-Fi Networking (`STA` + Fallback `AP`)
1. On boot, ESP32-S3 attempts to connect to configured `WIFI_SSID` / `WIFI_PASS` (`STA` mode) for up to `10 seconds`.
2. If connected, it disables Wi-Fi power-save (`esp_wifi_set_ps(WIFI_PS_NONE)`) to minimize latency and registers `MDNS.begin("rover")` (`http://rover.local`).
3. If connection fails, it automatically starts a Fallback Access Point:
   - **SSID:** `4WD-Vision-Rover`
   - **Password:** configurable in `config.h` (min 8 chars)
   - **Static IP:** `192.168.4.1`

### 5.4 Camera Configuration (`OV2640`)
- `pixel_format = PIXFORMAT_JPEG`
- `frame_size = FRAMESIZE_QVGA` (`320x240`, default for lowest latency & YOLOv8 input compatibility) or dynamically switchable to `FRAMESIZE_VGA` (`640x480`)
- `jpeg_quality = 12`
- `fb_location = CAMERA_FB_IN_PSRAM`
- `fb_count = 2` (double-buffered in 8 MB PSRAM)
- `grab_mode = CAMERA_GRAB_LATEST` (drops stale frames rather than building latency)

### 5.5 Onboard Safety & Closed-Loop Control (`Core 1`)
1. **Connection Watchdog (`500 ms`):**
   Every valid WebSocket command or `ping` updates `last_cmd_ms`. If `millis() - last_cmd_ms > 500`, motors immediately brake (`IN1=IN2=IN3=IN4=LOW`, `ENA=ENB=0`).
2. **HC-SR04 Hardware Reflex (`< 15.0 cm`):**
   - Echo ISR computes `distance_cm = pulse_us * 0.0343f / 2.0f` (median-filtered over 3 samples to reject acoustic spikes).
   - If `distance_cm > 1.5f && distance_cm < 15.0f` and requested direction is `"forward"`, the firmware overrides the motor output to **Active Brake**, sets `emergency_stop = true` in telemetry, and still permits `"backward"`, `"left"`, `"right"`, and `"stop"` maneuvers to escape.
3. **LM393 Wheel Odometry & Straight-Line PID:**
   - Optical sensors attach `IRAM_ATTR` interrupts on `RISING` edge with a `2 ms` software debounce filter (preventing false double-counts from slot edge jitter).
   - Every `20 ms` (`Δt = 0.02 s`), speed in ticks/sec (`tps`) is computed for left and right wheels (`20 ticks = 1 wheel revolution`; for `65 mm` wheels, `1 tick ≈ 1.02 cm`).
   - During `"forward"` or `"backward"` commands, a lightweight PI controller trims left/right PWM so both sides turn at equal speed despite motor manufacturing variance:
     $$e(t) = v_{\text{left}}(t) - v_{\text{right}}(t)$$
     $$\Delta u = K_p \cdot e(t) + K_i \int e(t)\,dt$$
     $$\text{PWM}_{\text{left}} = \text{clamp}(u_{\text{base}} - \Delta u,\; 0,\; \text{PWM}_{\max}), \quad \text{PWM}_{\text{right}} = \text{clamp}(u_{\text{base}} + \Delta u,\; 0,\; \text{PWM}_{\max})$$
   - Where `PWM_MAX = 153` (`60%` of `255`), mapping user `speed` (`0–100%`) linearly onto `[PWM_MIN_DEADBAND (70), PWM_MAX (153)]`.

---

## 6. Communication Protocols & JSON Schemas

### 6.1 Channel 1: Rover Video Stream
- **Endpoint:** `GET http://<rover-ip>:81/stream`
- **Content-Type:** `multipart/x-mixed-replace; boundary=123456789000000000000987654321`
- **Payload:** Raw JPEG frames at `20–25 FPS`. Dedicated port `:81` runs on its own socket/task so video bursts never head-of-line-block motor commands on `:80`.

### 6.2 Channel 2: Rover Control & Telemetry WebSocket
- **Endpoint:** `ws://<rover-ip>:80/ws`

#### Command Message (`Backend → Rover`, sent on state change or at `10–20 Hz` heartbeat)
```json
{
  "type": "cmd",
  "seq": 1042,
  "direction": "forward",
  "speed": 65
}
```
Optional differential drive message (used by smooth CNN / RL policies):
```json
{
  "type": "diff_cmd",
  "seq": 1043,
  "left_speed": 60,
  "right_speed": -45
}
```
*Field constraints:*
- `direction`: `"forward" | "backward" | "left" | "right" | "stop"`
- `speed`: integer `0..100` (mapped internally by firmware to safe PWM range `0..153`)
- `left_speed`, `right_speed`: signed integer `-100..100`

#### Heartbeat Message (`Backend → Rover`, every `200 ms` when idle)
```json
{
  "type": "ping",
  "ts": 1733411000123
}
```

#### Telemetry Message (`Rover → Backend`, `20 Hz`)
```json
{
  "type": "telemetry",
  "ts_ms": 84520,
  "distance_cm": 42.5,
  "left_ticks": 1280,
  "right_ticks": 1282,
  "left_tps": 34.2,
  "right_tps": 34.5,
  "emergency_stop": false,
  "wifi_rssi": -54
}
```

### 6.3 Channel 3: Backend ↔ Browser Web Dashboard
- **Annotated Video Stream:** `GET http://localhost:8000/api/video/stream?overlay=true` (`multipart/x-mixed-replace` JPEG with YOLOv8 bounding boxes, labels, zone lines, and FPS HUD).
- **Dashboard WebSocket:** `ws://localhost:8000/ws/dashboard`
  - **Browser → Backend:**
    - Manual Drive: `{"type": "manual_input", "direction": "forward", "speed": 60}`
    - Mode Switch: `{"type": "set_mode", "mode": "AUTO_RULE"}` (`"STOP" | "MANUAL" | "AUTO_RULE" | "AUTO_CNN" | "AUTO_RL"`)
    - Recorder Control: `{"type": "recorder", "enabled": true, "session_tag": "indoor_obstacle_run"}`
  - **Backend → Browser (`15–20 Hz`):**
    - Combined status packet containing latest Rover telemetry, connection status, active mode, YOLOv8 detections summary, inference FPS, and recorded frame count.

---

## 7. Control Station Backend Architecture (`backend/`)

### 7.1 Concurrency Model
The Python backend runs a single `asyncio` event loop via `Uvicorn` + `FastAPI`, offloading blocking CPU/GPU inference so WebSocket control stays responsive (`< 5 ms` loop jitter):
1. **`VideoReceiver` Task:** Async HTTP client (`httpx` / `aiohttp`) reading `:81/stream`, decoding JPEG into a single-slot `latest_frame` buffer (always overwrites older frames — zero queue lag).
2. **`RoverWebSocketClient` Task:** Persistent `websockets` client connected to `ws://<rover-ip>:80/ws` with exponential backoff reconnect (`0.5s → 2.0s`), streaming telemetry into `RoverState` and sending `ping` every `200 ms`.
3. **`VisionWorker` (Thread/Executor):** Runs **Ultralytics YOLOv8** (`yolov8n.pt` or custom weights) on `latest_frame` using automatic device selection (`cuda` → `mps` → `cpu`) via `asyncio.to_thread`, publishing `DetectionResult` + annotated JPEG frame.
4. **`NavigationLoop` Task (`20 Hz`):** Reads `RoverState` (telemetry + latest `DetectionResult`), invokes the active `BaseNavigationPolicy`, passes the output through safety checks, transmits the JSON command to the rover, and triggers `DatasetLogger` if recording is active.

### 7.2 Modular AI Policy Interface (`navigation/base.py`)
All driving modes implement a single unified contract so switching between Manual, Rule-Based, CNN, and RL requires zero plumbing changes:

```python
from abc import ABC, abstractmethod
from dataclasses import dataclass
import numpy as np

@dataclass
class Observation:
    frame_bgr: np.ndarray | None
    detections: list[dict]        # [{"class": str, "conf": float, "bbox_xyxy": [x1,y1,x2,y2]}]
    distance_cm: float
    left_tps: float
    right_tps: float
    emergency_stop: bool

@dataclass
class ControlAction:
    direction: str                # "forward" | "backward" | "left" | "right" | "stop"
    speed: int                    # 0..100

class BaseNavigationPolicy(ABC):
    @abstractmethod
    def compute_action(self, obs: Observation) -> ControlAction:
        ...
```

### 7.3 Phase 1 Algorithm: `RuleBasedYoloPolicy` (YOLOv8 + HC-SR04 Sensor Fusion)
1. **Frame Partitioning:** Divide frame width $W$ into three horizontal sectors:
   - **Left Zone:** $[0,\; 0.33W)$
   - **Center Corridor:** $[0.33W,\; 0.67W]$
   - **Right Zone:** $(0.67W,\; W]$
2. **Visual Proximity Estimation:** For every obstacle bounding box $(x_1, y_1, x_2, y_2)$ with confidence $\ge 0.45$, compute normalized bottom-edge closeness $p = y_2 / H \in [0, 1]$ (objects lower in the ground-plane frame are physically closer to the rover).
3. **Decision Hierarchy (evaluated top-to-bottom):**
   - **Rule 1 — Critical Ultrasonic Reflex (`distance_cm < 20 cm` or `emergency_stop == True`):**
     Execute short reverse (`"backward"`, `speed = 45` for `400 ms`), then pivot toward the freer visual side (`"left"` or `"right"`, `speed = 55` for `450 ms`).
   - **Rule 2 — Caution Zone (`20 cm <= distance_cm < 40 cm` or Center obstacle with $p > 0.75$):**
     Compare obstacle density/closeness in Left vs. Right zones → pivot toward the clearer side (`"left"` or `"right"`, `speed = 50`).
   - **Rule 3 — Side Grazing Obstacle (Left or Right obstacle with $p > 0.80$):**
     Steer gently away from the occupied side.
   - **Rule 4 — Clear Corridor:**
     Drive `"forward"` at cruise speed (`speed = 60`), scaling down proportionally to `40` when `40 cm <= distance_cm < 70 cm`.

### 7.4 Built-in Dataset Recorder (`recorder/dataset_logger.py`)
To power **Phase 2 (Behavioral Cloning CNN)** and **Phase 3 (RL)** without rewriting data tooling:
- When `REC` is enabled during Manual (or expert) driving, the recorder samples synchronized tuples at `10 Hz` (only when `direction != "stop"` or on state transitions to avoid idle dataset imbalance).
- Storage format per session (`ml/datasets/session_YYYYMMDD_HHMMSS/`):
  - `frames/000001.jpg` (`320x240` raw camera frame)
  - `samples.jsonl` (one JSON record per frame):
    ```json
    {"frame": "frames/000001.jpg", "ts_ms": 84520, "distance_cm": 68.4, "left_tps": 32.0, "right_tps": 32.5, "direction": "forward", "speed": 60, "mode": "MANUAL"}
    ```

### 7.5 Phase 2 & Phase 3 Model Adapters
- **`BehavioralCloningPolicy` (`cnn_policy.py`):** Loads an exported TorchScript / ONNX **MobileNetV3-Small** model taking a normalized `224x224` RGB tensor concatenated with `[distance_cm / 400.0, left_tps / 60.0, right_tps / 60.0]` and outputting discrete `direction` logits + `speed` scalar.
- **`RLPolicy` (`rl_policy.py`):** Loads a **Stable-Baselines3** (`PPO.load(...)` or `DQN.load(...)`) checkpoint, formatting `Observation` into the exact `gymnasium.spaces.Dict` space used in `ml/phase3_rl/rover_env.py`.

---

## 8. Database & Hybrid Storage Specification (PostgreSQL + Filesystem)

### 8.1 Storage Partitioning Strategy
To prevent binary media I/O from degrading relational query performance or real-time control latency, storage is strictly split into two layers:
1. **Native PostgreSQL (`rover_db`, no Docker):** Runs directly as a native OS service (e.g., PostgreSQL 16+ via Homebrew / native installer) accessed asynchronously through **SQLAlchemy 2.0 (`asyncpg`)** with schema migrations managed by **Alembic**. Stores structured mission metadata, downsampled telemetry time-series, safety audit events, AI model registry records, and persistent tuning settings.
2. **Local Filesystem (`ml/`):** Stores high-rate raw JPEG frames (`ml/datasets/<session_id>/frames/*.jpg`), synchronized ML training manifests (`samples.jsonl`), and neural network weights (`ml/weights/*.pt`, `*.onnx`, `*.zip`). PostgreSQL stores only relative file paths and summary metadata pointing to these artifacts.

### 8.2 Entity-Relationship Diagram (5-Table Schema)

```mermaid
erDiagram
    SESSIONS ||--o{ TELEMETRY_LOGS : "records (2-5 Hz)"
    SESSIONS ||--o{ SAFETY_EVENTS : "logs"
    AI_MODELS ||--o{ SESSIONS : "used_in"

    SESSIONS {
        uuid id PK
        varchar name
        varchar mode "MANUAL | AUTO_RULE | AUTO_CNN | AUTO_RL"
        uuid active_model_id FK "nullable"
        timestamptz started_at
        timestamptz ended_at "nullable"
        float total_distance_m
        int collision_estop_count
        varchar dataset_path "nullable (ml/datasets/...)"
        int recorded_frames
        text notes
    }

    TELEMETRY_LOGS {
        bigserial id PK
        uuid session_id FK
        timestamptz recorded_at
        bigint rover_ts_ms
        float distance_cm
        bigint left_ticks
        bigint right_ticks
        float left_tps
        float right_tps
        boolean emergency_stop
        int wifi_rssi
        varchar cmd_direction
        int cmd_speed
    }

    SAFETY_EVENTS {
        bigserial id PK
        uuid session_id FK
        timestamptz occurred_at
        varchar event_type "EMERGENCY_STOP | WATCHDOG | WIFI_LOST | MODE_CHANGE"
        varchar severity "INFO | WARN | CRITICAL"
        jsonb details
    }

    AI_MODELS {
        uuid id PK
        varchar name
        varchar phase "YOLO | CNN_BC | RL_PPO | RL_DQN"
        varchar version
        varchar weights_path
        jsonb metrics "mAP, val_loss, mean_reward"
        boolean is_active
        timestamptz created_at
    }

    SYSTEM_SETTINGS {
        varchar key PK
        jsonb value
        varchar description
        timestamptz updated_at
    }
```

### 8.3 Table Specifications & Indexing Rules
1. **`sessions`:** Created automatically when the operator starts a driving run or dataset recording; finalized (`ended_at`, `total_distance_m`) when stopped.
2. **`telemetry_logs`:**
   - **Downsampling & Async Batching:** While the rover streams telemetry at `20 Hz` for live control, the backend `TelemetryBatchWriter` samples at **`4 Hz` (`250 ms`)** into an in-memory queue and flushes batch `INSERT` statements every **`1.0 second`**. This keeps PostgreSQL write load negligible and guarantees zero blocking on the `NavigationLoop`.
   - **Indexes:** Composite B-Tree index `ix_telemetry_session_time (session_id, recorded_at)` for instant time-series chart retrieval on `/sessions`.
3. **`safety_events`:** Written immediately on state transitions (e.g., `HC-SR04 < 15 cm` trigger, Watchdog timeout, Wi-Fi reconnect, or manual `Spacebar` E-Stop) with contextual `JSONB` payload (e.g., `{"distance_cm": 12.4, "last_speed": 60}`).
4. **`ai_models`:** Registry of available model checkpoints in `ml/weights/`. Partial unique index `uq_active_model_per_phase ON ai_models(phase) WHERE is_active = true` ensures at most one model per phase (`YOLO`, `CNN_BC`, `RL`) is marked active at any time.
5. **`system_settings`:** Key-value `JSONB` table seeded on first boot (`safe_stop_cm`, `caution_cm`, `default_cruise_speed`, `yolo_conf`, `pid_kp`, `pid_ki`). Updating a setting via REST API persists to PostgreSQL and hot-reloads `RoverState` in memory immediately.

### 8.4 Backend REST API Endpoints (Supporting Next.js & PostgreSQL)
| Method & Path | Description |
| :--- | :--- |
| `GET /api/sessions` | Paginated list of past driving sessions with summary metrics |
| `POST /api/sessions/start` | Start a new tracked mission session (optionally linked to Dataset Recorder) |
| `POST /api/sessions/{id}/stop` | Close active session and compute final `total_distance_m` |
| `GET /api/sessions/{id}/telemetry` | Fetch `telemetry_logs` series + `safety_events` for replay charts |
| `DELETE /api/sessions/{id}` | Delete session record (with optional flag to delete `dataset_path` on disk) |
| `GET /api/models` | List all registered AI models (`YOLO`, `CNN_BC`, `RL`) and active status |
| `POST /api/models` | Register a new trained `.pt` / `.onnx` / `.zip` weight file in `ml/weights/` |
| `POST /api/models/{id}/activate` | Hot-swap active model weights in `VisionWorker` or `NavigationManager` |
| `GET /api/settings` | Retrieve all runtime parameters from `system_settings` |
| `PATCH /api/settings` | Update runtime parameters in PostgreSQL and broadcast changes live |

---

## 9. Operator Web Dashboard Specification (`frontend/` — Next.js)

### 9.1 Frontend Tech Stack & State Architecture
- **Framework:** **Next.js (App Router)** with **React 18/19** and **TypeScript**.
- **Styling:** **Tailwind CSS** configured with a high-contrast dark **Mission Control** theme (`slate-950` background, emerald/amber/rose semantic telemetry accents) + **Lucide React** icons.
- **Real-Time State (`Zustand`):** `useRoverStore` receives `20 Hz` WebSocket packets from `ws://localhost:8000/ws/dashboard`. Components subscribe via granular selectors (e.g., `useRoverStore(s => s.telemetry.distance_cm)`) so high-frequency sensor updates never re-render the video viewport or navigation layout.
- **Charts:** **Recharts** (or lightweight Canvas sparklines in Live Cockpit) for historical telemetry replay and left/right wheel synchronization plots.
- **Global Safety Binding:** Root `layout.tsx` attaches a global `Spacebar` listener that dispatches an immediate `"stop"` command + switches mode to `STOP` from anywhere in the app.

### 9.2 Three-Section Application Structure (App Router)

#### 1. `/` — Live Cockpit (Zero-Scroll `100vh` Mission Control)
- **Top HUD Bar:** Connection pill (`CONNECTED` / `RECONNECTING` / `AP FALLBACK`), Wi-Fi RSSI (`dBm`), WebSocket RTT (`ms`), YOLOv8 FPS, active session timer, and prominent red **`EMERGENCY STOP [Space]`** button.
- **Center Viewport (`VideoViewport.tsx`):**
  - Renders `http://localhost:8000/api/video/stream`.
  - Overlay controls: toggle **YOLOv8 Bounding Boxes & Labels**, **Left/Center/Right Corridor Grid**, and **Resolution (`QVGA` / `VGA`)**.
- **Right Control Sidebar (`ControlSidebar.tsx` & `RecorderCard.tsx`):**
  - **Mode Switcher:** `STOP` | `MANUAL (WASD)` | `AUTO: YOLOv8 + Sonar` | `AUTO: CNN` | `AUTO: RL`.
  - **Interactive WASD / Arrow Pad:** Highlights pressed keys in real time; sends `"stop"` immediately on `keyup` or window blur.
  - **Throttle Cap Slider:** `30% – 100%` max speed limiter.
  - **Dataset Recorder Card:** Session name input, `REC / STOP` toggle, live saved-frame badge, and active session link.
- **Bottom Telemetry Strip (`TelemetryStrip.tsx`):**
  - **HC-SR04 Proximity Gauge:** Numeric distance (`cm`) + color-coded bar (`Green > 50 cm`, `Amber 20–50 cm`, `Red < 20 cm` + flashing `OBSTACLE BRAKE` badge).
  - **LM393 Odometry & Wheel Sync:** Traveled distance (`m`), rolling 15-second dual-line sparkline comparing `left_tps` vs. `right_tps`, and live `safety_events` ticker.

#### 2. `/sessions` — Sessions, Telemetry Replay & Datasets
- **Mission History Table:** Lists all runs from PostgreSQL `sessions` (date, duration, mode, model used, distance traveled in meters, E-Stop count, recorded dataset frame count).
- **Interactive Session Inspector:** Selecting a session loads synchronized **Recharts** graphs from `telemetry_logs`:
  - Ultrasonic distance (`cm`) over time with `safety_events` markers overlaid.
  - Left vs. Right wheel speed (`tps`) curve to evaluate PID straight-line accuracy.
- **Dataset Management:** Shows disk path (`ml/datasets/session_...`), frame count, and action distribution histogram (`forward` / `left` / `right` / `backward` balance) to verify dataset quality prior to Phase 2 CNN training.

#### 3. `/settings` — System Settings & AI Models Registry
- **Live Parameter Tuning (`TuningForm.tsx`):** Edit and persist `safe_stop_cm`, `caution_cm`, `default_cruise_speed`, `yolo_confidence_threshold`, and PID gains (`Kp`, `Ki`) directly into PostgreSQL `system_settings` without restarting FastAPI.
- **AI Model Registry (`ModelRegistry.tsx`):**
  - View registered checkpoints across `YOLO`, `CNN_BC`, and `RL` phases with stored evaluation metrics (`mAP@50`, validation accuracy, mean episode reward).
  - Register newly trained weights from `ml/weights/` and click **`Activate`** to hot-swap the running model in the backend.

---

## 10. Configuration Management

### 10.1 Firmware Configuration (`firmware/include/config.h`)
Centralizes all compile-time hardware and control parameters:
- `WIFI_SSID`, `WIFI_PASSWORD`, `AP_SSID`, `AP_PASSWORD`
- Pin definitions (matching Section 4.3)
- `PWM_FREQUENCY_HZ = 1000`, `PWM_RESOLUTION_BITS = 8`, `PWM_MIN = 70`, `PWM_MAX = 153`
- `WATCHDOG_TIMEOUT_MS = 500`, `EMERGENCY_STOP_CM = 15.0f`
- `PID_KP = 1.2f`, `PID_KI = 0.4f`, `ENCODER_SLOTS_PER_REV = 20`

### 10.2 Backend & Frontend Configuration (`backend/.env`, `config.yaml`, `frontend/.env.local`)

**`backend/.env` (Native PostgreSQL connection):**
```ini
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/mars_rover
ROVER_HOST=rover.local
```

**`backend/config.yaml`:**
```yaml
rover:
  host: "rover.local"          # Or static IP e.g. "192.168.1.120" / "192.168.4.1"
  ws_port: 80
  stream_port: 81
  heartbeat_interval_ms: 200

database:
  telemetry_sample_hz: 4       # Downsampled DB logging rate (2-5 Hz)
  batch_flush_interval_s: 1.0

vision:
  yolo_weights: "../ml/weights/yolov8n.pt"
  confidence_threshold: 0.45
  imgsz: 320
  device: "auto"               # auto -> cuda | mps | cpu

navigation:
  loop_hz: 20
  safe_stop_cm: 20.0
  caution_cm: 40.0
  default_cruise_speed: 60

recorder:
  output_dir: "../ml/datasets"
  sample_hz: 10
```

**`frontend/.env.local`:**
```ini
NEXT_PUBLIC_API_BASE_URL=http://localhost:8000
NEXT_PUBLIC_WS_URL=ws://localhost:8000/ws/dashboard
```

---

## 11. Verification, Testing & Acceptance Criteria

### 11.1 Bench Bring-up Checklist (Wheels Off the Ground)
1. **Power Rail Verification:** Confirm `LM2596` LED displays **`5.0V`** before connecting ESP32-S3; verify `HC-SR04 ECHO` divider never exceeds `3.3V`.
2. **Database & Backend Boot:** Create local database (`createdb mars_rover`), run `alembic upgrade head`, verify all 5 PostgreSQL tables and default `system_settings` seed rows exist.
3. **Motor Polarity & PWM Cap Test:** From the Next.js `/` Live Cockpit, command `forward`, `backward`, `left`, `right` at `speed = 50`; confirm all 4 wheels spin in the expected direction and effective motor terminal voltage stays `<= 6.0V`.
4. **Encoder Interrupt Check:** Rotate left and right wheels 1 full turn by hand; verify `left_ticks` and `right_ticks` increment by `~20` without spurious jumps.
5. **Safety Failsafes Check:**
   - Place hand `< 15 cm` in front of `HC-SR04` while running `forward` → motors must stop immediately (`emergency_stop: true`), a `SAFETY_EVENTS` row is persisted in PostgreSQL, and `backward` remains functional.
   - Disconnect Backend WebSocket while wheels spin → motors must stop within `500 ms`.

### 11.2 System Integration & AI Acceptance Tests
- **Video Throughput:** Sustain `20–25 FPS` on `:81/stream` and Next.js Live Cockpit for 15 minutes continuously without PSRAM allocation failures, UI frame drops, or Wi-Fi disconnects.
- **Straight-Line Drift Test:** Drive `3 meters` forward on flat indoor flooring with PID enabled; lateral drift must be `< 10 cm`.
- **Autonomous Obstacle Avoidance (Phase 1):** Rover navigates an indoor test area containing boxes, walls, and chair legs for `5 minutes` continuously with **zero physical collisions**.
- **PostgreSQL & Dataset Integrity:** Complete a `2-minute` recorded run, open `/sessions` in Next.js, verify `telemetry_logs` charts render smoothly, and confirm `samples.jsonl` timestamps align 1-to-1 with saved JPEG frames on disk.
