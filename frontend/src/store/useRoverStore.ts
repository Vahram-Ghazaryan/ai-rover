"use client";

import { create } from "zustand";

export type RoverConnectionStatus = "CONNECTED" | "RECONNECTING" | "DISCONNECTED";
export type NavigationMode = "STOP" | "MANUAL" | "AUTO_RULE" | "AUTO_CNN" | "AUTO_RL";
export type DriveDirection = "forward" | "backward" | "left" | "right" | "stop";
export type VideoResolution = "QVGA" | "VGA";
export type PlannerAlgorithm = "astar" | "dijkstra";

export interface PlannerSlice {
  gridCells: number;
  cellSizeM: number;
  halfExtentM: number;
  pose: { x: number; y: number; theta: number };
  occupiedCells: [number, number][];
  freeCells: [number, number][];
  goal: { x: number; y: number } | null;
  path: [number, number][];
  algorithm: PlannerAlgorithm;
  goalReached: boolean;
}

export interface DetectionItem {
  label: string;
  category?: string;
  confidence: number;
  bbox: [number, number, number, number];
}

export interface TelemetryPoint {
  ts: number;
  left_tps: number;
  right_tps: number;
  distance_cm: number;
}

export interface SafetyEventItem {
  id: string;
  ts: number;
  type: "OBSTACLE_BRAKE" | "WATCHDOG" | "E_STOP" | "MODE_CHANGE" | "LINK";
  severity: "critical" | "warning" | "info";
  message: string;
}

export interface ConnectionSlice {
  dashboardConnected: boolean;
  roverStatus: RoverConnectionStatus;
  wsRttMs: number | null;
  wifiRssi: number;
}

export interface TelemetrySlice {
  tsMs: number;
  distanceCm: number;
  leftTicks: number;
  rightTicks: number;
  leftTps: number;
  rightTps: number;
  emergencyStop: boolean;
  distanceMeters: number;
}

export interface VisionSlice {
  detections: DetectionItem[];
  detectionCount: number;
  inferenceFps: number;
  streamFps: number;
  showBoxes: boolean;
  showCorridorGrid: boolean;
  resolution: VideoResolution;
}

export interface ControlSlice {
  mode: NavigationMode;
  cmdDirection: DriveDirection | string;
  cmdSpeed: number;
  maxThrottle: number;
  activeKeys: DriveDirection[];
  sessionStartedAt: number | null;
}

export interface RecorderSlice {
  enabled: boolean;
  sessionTag: string;
  recordedFrames: number;
  sessionId: string | null;
  sessionName: string | null;
}

export interface DashboardStatusPacket {
  type: "status";
  connection_status: RoverConnectionStatus;
  ws_rtt_ms: number | null;
  mode: NavigationMode;
  telemetry: {
    ts_ms: number;
    distance_cm: number;
    left_ticks: number;
    right_ticks: number;
    left_tps: number;
    right_tps: number;
    emergency_stop: boolean;
    wifi_rssi: number;
  };
  command: {
    direction: string;
    speed: number;
    left_speed?: number | null;
    right_speed?: number | null;
  };
  vision: {
    detections: DetectionItem[];
    detection_count: number;
    inference_fps: number;
    stream_fps: number;
  };
  recorder: {
    enabled: boolean;
    session_tag: string | null;
    recorded_frames: number;
  };
  session?: {
    id: string | null;
    name: string | null;
  };
  planner?: {
    grid_cells: number;
    cell_size_m: number;
    half_extent_m: number;
    pose: { x: number; y: number; theta: number };
    occupied_cells: [number, number][];
    free_cells: [number, number][];
    goal: { x: number; y: number } | null;
    path: [number, number][];
    algorithm: PlannerAlgorithm;
    goal_reached: boolean;
  };
}

export type WsSender = (payload: Record<string, unknown>) => boolean;

interface RoverStoreState {
  connection: ConnectionSlice;
  telemetry: TelemetrySlice;
  telemetryHistory: TelemetryPoint[];
  safetyEvents: SafetyEventItem[];
  vision: VisionSlice;
  control: ControlSlice;
  recorder: RecorderSlice;
  planner: PlannerSlice;
  _wsSender: WsSender | null;

  // Actions
  setWsSender: (sender: WsSender | null) => void;
  setDashboardConnected: (connected: boolean) => void;
  ingestStatusPacket: (packet: DashboardStatusPacket) => void;

  // UI/Control actions
  setShowBoxes: (show: boolean) => void;
  setShowCorridorGrid: (show: boolean) => void;
  setResolution: (res: VideoResolution) => void;
  setMaxThrottle: (throttle: number) => void;
  setActiveKeys: (keys: DriveDirection[]) => void;
  setRecorderTag: (tag: string) => void;

  // Outbound command helpers
  sendMode: (mode: NavigationMode) => void;
  sendManualInput: (direction: DriveDirection, speed: number) => void;
  sendRecorderToggle: (enabled: boolean, sessionTag?: string) => void;
  sendSetGoal: (x: number, y: number, algorithm?: PlannerAlgorithm) => void;
  sendClearGoal: () => void;
  sendPlannerAlgorithm: (algorithm: PlannerAlgorithm) => void;
  sendResetMap: () => void;
  triggerEmergencyStop: () => void;
  addSafetyEvent: (event: Omit<SafetyEventItem, "id" | "ts">) => void;
}

// 1 wheel revolution = 20 encoder slots, 65mm wheel diameter => ~1.021 cm/tick
const METERS_PER_TICK = (Math.PI * 0.065) / 20;
const HISTORY_WINDOW_MS = 15_000;
const MAX_HISTORY_POINTS = 320;
const MAX_SAFETY_EVENTS = 40;

let eventCounter = 0;
function nextEventId(): string {
  eventCounter += 1;
  return `evt-${Date.now()}-${eventCounter}`;
}

export const useRoverStore = create<RoverStoreState>((set, get) => ({
  connection: {
    dashboardConnected: false,
    roverStatus: "DISCONNECTED",
    wsRttMs: null,
    wifiRssi: 0,
  },
  telemetry: {
    tsMs: 0,
    distanceCm: 0,
    leftTicks: 0,
    rightTicks: 0,
    leftTps: 0,
    rightTps: 0,
    emergencyStop: false,
    distanceMeters: 0,
  },
  telemetryHistory: [],
  safetyEvents: [],
  vision: {
    detections: [],
    detectionCount: 0,
    inferenceFps: 0,
    streamFps: 0,
    showBoxes: true,
    showCorridorGrid: true,
    resolution: "QVGA",
  },
  control: {
    mode: "STOP",
    cmdDirection: "stop",
    cmdSpeed: 0,
    maxThrottle: 70,
    activeKeys: [],
    sessionStartedAt: null,
  },
  recorder: {
    enabled: false,
    sessionTag: "virtual_run_01",
    recordedFrames: 0,
    sessionId: null,
    sessionName: null,
  },
  planner: {
    gridCells: 160,
    cellSizeM: 0.05,
    halfExtentM: 4.0,
    pose: { x: 0, y: 0, theta: 0 },
    occupiedCells: [],
    freeCells: [],
    goal: null,
    path: [],
    algorithm: "astar",
    goalReached: false,
  },
  _wsSender: null,

  setWsSender: (sender) => set({ _wsSender: sender }),

  setDashboardConnected: (connected) =>
    set((state) => {
      if (state.connection.dashboardConnected === connected) return state;
      const nextEvents = [...state.safetyEvents];
      nextEvents.unshift({
        id: nextEventId(),
        ts: Date.now(),
        type: "LINK",
        severity: connected ? "info" : "warning",
        message: connected ? "Dashboard WS connected" : "Dashboard WS reconnecting...",
      });
      return {
        connection: {
          ...state.connection,
          dashboardConnected: connected,
          roverStatus: connected ? state.connection.roverStatus : "DISCONNECTED",
        },
        safetyEvents: nextEvents.slice(0, MAX_SAFETY_EVENTS),
      };
    }),

  ingestStatusPacket: (packet) =>
    set((state) => {
      const now = Date.now();
      const t = packet.telemetry;
      const avgTicks = (Math.abs(t.left_ticks) + Math.abs(t.right_ticks)) * 0.5;
      const distanceMeters = Number((avgTicks * METERS_PER_TICK).toFixed(2));

      // Append to rolling 15s sparkline buffer
      const cutoff = now - HISTORY_WINDOW_MS;
      const filteredHistory = state.telemetryHistory.filter((p) => p.ts >= cutoff);
      filteredHistory.push({
        ts: now,
        left_tps: t.left_tps,
        right_tps: t.right_tps,
        distance_cm: t.distance_cm,
      });
      if (filteredHistory.length > MAX_HISTORY_POINTS) {
        filteredHistory.splice(0, filteredHistory.length - MAX_HISTORY_POINTS);
      }

      // Track notable state transitions in safetyEvents ticker
      const nextEvents = [...state.safetyEvents];
      let eventsChanged = false;

      if (t.emergency_stop && !state.telemetry.emergencyStop) {
        nextEvents.unshift({
          id: nextEventId(),
          ts: now,
          type: "OBSTACLE_BRAKE",
          severity: "critical",
          message: `OBSTACLE BRAKE triggered at ${t.distance_cm.toFixed(1)} cm`,
        });
        eventsChanged = true;
      }
      if (packet.mode !== state.control.mode) {
        nextEvents.unshift({
          id: nextEventId(),
          ts: now,
          type: "MODE_CHANGE",
          severity: packet.mode === "STOP" ? "warning" : "info",
          message: `Mode switched: ${state.control.mode} → ${packet.mode}`,
        });
        eventsChanged = true;
      }
      if (packet.connection_status !== state.connection.roverStatus) {
        nextEvents.unshift({
          id: nextEventId(),
          ts: now,
          type: "LINK",
          severity: packet.connection_status === "CONNECTED" ? "info" : "warning",
          message: `Rover link: ${packet.connection_status}`,
        });
        eventsChanged = true;
      }

      const nextSessionStartedAt =
        packet.mode !== "STOP"
          ? state.control.sessionStartedAt ?? now
          : state.control.sessionStartedAt;

      return {
        connection: {
          dashboardConnected: true,
          roverStatus: packet.connection_status,
          wsRttMs: packet.ws_rtt_ms,
          wifiRssi: t.wifi_rssi,
        },
        telemetry: {
          tsMs: t.ts_ms,
          distanceCm: t.distance_cm,
          leftTicks: t.left_ticks,
          rightTicks: t.right_ticks,
          leftTps: t.left_tps,
          rightTps: t.right_tps,
          emergencyStop: t.emergency_stop,
          distanceMeters,
        },
        telemetryHistory: filteredHistory,
        safetyEvents: eventsChanged ? nextEvents.slice(0, MAX_SAFETY_EVENTS) : state.safetyEvents,
        vision: {
          ...state.vision,
          detections: packet.vision.detections ?? [],
          detectionCount: packet.vision.detection_count ?? 0,
          inferenceFps: packet.vision.inference_fps ?? 0,
          streamFps: packet.vision.stream_fps ?? 0,
        },
        control: {
          ...state.control,
          mode: packet.mode,
          cmdDirection: packet.command?.direction ?? "stop",
          cmdSpeed: packet.command?.speed ?? 0,
          sessionStartedAt: nextSessionStartedAt,
        },
        recorder: {
          ...state.recorder,
          enabled: packet.recorder?.enabled ?? false,
          sessionTag: packet.recorder?.session_tag ?? state.recorder.sessionTag,
          recordedFrames: packet.recorder?.recorded_frames ?? 0,
          sessionId: packet.session?.id ?? null,
          sessionName: packet.session?.name ?? null,
        },
        planner: packet.planner
          ? {
              gridCells: packet.planner.grid_cells,
              cellSizeM: packet.planner.cell_size_m,
              halfExtentM: packet.planner.half_extent_m,
              pose: packet.planner.pose,
              occupiedCells: packet.planner.occupied_cells,
              freeCells: packet.planner.free_cells,
              goal: packet.planner.goal,
              path: packet.planner.path,
              algorithm: packet.planner.algorithm,
              goalReached: packet.planner.goal_reached,
            }
          : state.planner,
      };
    }),

  setShowBoxes: (show) =>
    set((state) => ({
      vision: { ...state.vision, showBoxes: show },
    })),

  setShowCorridorGrid: (show) =>
    set((state) => ({
      vision: { ...state.vision, showCorridorGrid: show },
    })),

  setResolution: (resolution) =>
    set((state) => ({
      vision: { ...state.vision, resolution },
    })),

  setMaxThrottle: (maxThrottle) => {
    const clamped = Math.max(30, Math.min(100, Math.round(maxThrottle)));
    set((state) => ({
      control: { ...state.control, maxThrottle: clamped },
    }));
    const sender = get()._wsSender;
    if (sender) {
      sender({ type: "set_throttle", max_throttle: clamped });
    }
  },

  setActiveKeys: (keys) =>
    set((state) => ({
      control: { ...state.control, activeKeys: keys },
    })),

  setRecorderTag: (sessionTag) =>
    set((state) => ({
      recorder: { ...state.recorder, sessionTag },
    })),

  sendMode: (mode) => {
    const sender = get()._wsSender;
    if (sender) {
      sender({ type: "set_mode", mode });
    }
    set((state) => ({
      control: {
        ...state.control,
        mode,
        sessionStartedAt: mode !== "STOP" ? state.control.sessionStartedAt ?? Date.now() : null,
      },
    }));
  },

  sendManualInput: (direction, speed) => {
    const { _wsSender, control } = get();
    if (_wsSender) {
      _wsSender({
        type: "manual_input",
        direction,
        speed,
        max_throttle: control.maxThrottle,
      });
    }
  },

  sendRecorderToggle: (enabled, sessionTag) => {
    const { _wsSender, recorder } = get();
    const tag = sessionTag ?? recorder.sessionTag;
    if (_wsSender) {
      _wsSender({
        type: "recorder",
        enabled,
        session_tag: tag || "session",
      });
    }
    set((state) => ({
      recorder: { ...state.recorder, enabled, sessionTag: tag },
    }));
  },

  sendSetGoal: (x, y, algorithm) => {
    const { _wsSender, planner } = get();
    const algo = algorithm ?? planner.algorithm;
    if (_wsSender) {
      _wsSender({ type: "set_goal", x, y, algorithm: algo });
    }
    set((state) => ({
      planner: {
        ...state.planner,
        goal: { x, y },
        algorithm: algo,
        goalReached: false,
      },
    }));
  },

  sendClearGoal: () => {
    const sender = get()._wsSender;
    if (sender) {
      sender({ type: "clear_goal" });
    }
    set((state) => ({
      planner: { ...state.planner, goal: null, path: [], goalReached: false },
    }));
  },

  sendPlannerAlgorithm: (algorithm) => {
    const sender = get()._wsSender;
    if (sender) {
      sender({ type: "set_planner_algorithm", algorithm });
    }
    set((state) => ({
      planner: { ...state.planner, algorithm },
    }));
  },

  sendResetMap: () => {
    const sender = get()._wsSender;
    if (sender) {
      sender({ type: "reset_map" });
    }
    set((state) => ({
      planner: {
        ...state.planner,
        pose: { x: 0, y: 0, theta: 0 },
        occupiedCells: [],
        freeCells: [],
        goal: null,
        path: [],
        goalReached: false,
      },
    }));
  },

  triggerEmergencyStop: () => {
    const sender = get()._wsSender;
    if (sender) {
      sender({ type: "emergency_stop" });
      sender({ type: "manual_input", direction: "stop", speed: 0 });
      sender({ type: "set_mode", mode: "STOP" });
    }
    set((state) => {
      const nextEvents = [
        {
          id: nextEventId(),
          ts: Date.now(),
          type: "E_STOP" as const,
          severity: "critical" as const,
          message: "Operator EMERGENCY STOP triggered [Space]",
        },
        ...state.safetyEvents,
      ].slice(0, MAX_SAFETY_EVENTS);
      return {
        control: {
          ...state.control,
          mode: "STOP",
          cmdDirection: "stop",
          cmdSpeed: 0,
          activeKeys: [],
        },
        safetyEvents: nextEvents,
      };
    });
  },

  addSafetyEvent: (event) =>
    set((state) => ({
      safetyEvents: [
        { ...event, id: nextEventId(), ts: Date.now() },
        ...state.safetyEvents,
      ].slice(0, MAX_SAFETY_EVENTS),
    })),
}));
