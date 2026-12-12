import assert from "node:assert/strict";
import test from "node:test";
import { useRoverStore, type DashboardStatusPacket } from "../src/store/useRoverStore.ts";

function makePacket(overrides: Partial<DashboardStatusPacket> = {}): DashboardStatusPacket {
  return {
    type: "status",
    connection_status: "CONNECTED",
    ws_rtt_ms: 12.4,
    mode: "MANUAL",
    telemetry: {
      ts_ms: 1000,
      distance_cm: 85.5,
      left_ticks: 100,
      right_ticks: 100,
      left_tps: 18.2,
      right_tps: 18.0,
      emergency_stop: false,
      wifi_rssi: -48,
    },
    command: {
      direction: "forward",
      speed: 60,
    },
    vision: {
      detections: [],
      detection_count: 0,
      inference_fps: 22.5,
      stream_fps: 24.0,
    },
    recorder: {
      enabled: false,
      session_tag: "test_run",
      recorded_frames: 0,
    },
    ...overrides,
  };
}

test("ingestStatusPacket updates slices and computes odometry meters", () => {
  const store = useRoverStore.getState();
  store.ingestStatusPacket(makePacket());

  const next = useRoverStore.getState();
  assert.equal(next.connection.roverStatus, "CONNECTED");
  assert.equal(next.connection.wsRttMs, 12.4);
  assert.equal(next.connection.wifiRssi, -48);
  assert.equal(next.telemetry.distanceCm, 85.5);
  // 100 ticks * (pi * 0.065 / 20) ≈ 1.02 m
  assert.equal(next.telemetry.distanceMeters, 1.02);
  assert.equal(next.control.mode, "MANUAL");
  assert.equal(next.vision.inferenceFps, 22.5);
  assert.ok(next.telemetryHistory.length >= 1);
});

test("ingestStatusPacket logs OBSTACLE_BRAKE when emergency_stop transitions to true", () => {
  const store = useRoverStore.getState();
  store.ingestStatusPacket(makePacket());
  store.ingestStatusPacket(
    makePacket({
      telemetry: {
        ts_ms: 1050,
        distance_cm: 12.3,
        left_ticks: 102,
        right_ticks: 102,
        left_tps: 0,
        right_tps: 0,
        emergency_stop: true,
        wifi_rssi: -48,
      },
    })
  );

  const next = useRoverStore.getState();
  assert.equal(next.telemetry.emergencyStop, true);
  assert.equal(next.safetyEvents[0]?.type, "OBSTACLE_BRAKE");
  assert.equal(next.safetyEvents[0]?.severity, "critical");
});

test("triggerEmergencyStop sends stop commands and switches mode to STOP", () => {
  const sent: Record<string, unknown>[] = [];
  const store = useRoverStore.getState();
  store.setWsSender((payload) => {
    sent.push(payload);
    return true;
  });
  store.sendMode("MANUAL");
  sent.length = 0;

  store.triggerEmergencyStop();

  const next = useRoverStore.getState();
  assert.equal(next.control.mode, "STOP");
  assert.equal(next.control.cmdDirection, "stop");
  assert.equal(next.control.cmdSpeed, 0);
  assert.deepEqual(next.control.activeKeys, []);
  assert.deepEqual(
    sent.map((p) => p.type),
    ["emergency_stop", "manual_input", "set_mode"]
  );
  assert.equal(sent[2]?.mode, "STOP");
});

test("setMaxThrottle clamps between 30 and 100", () => {
  const sent: Record<string, unknown>[] = [];
  const store = useRoverStore.getState();
  store.setWsSender((payload) => {
    sent.push(payload);
    return true;
  });

  store.setMaxThrottle(10);
  assert.equal(useRoverStore.getState().control.maxThrottle, 30);
  assert.equal(sent.at(-1)?.max_throttle, 30);

  store.setMaxThrottle(140);
  assert.equal(useRoverStore.getState().control.maxThrottle, 100);
  assert.equal(sent.at(-1)?.max_throttle, 100);
});

test("vision display toggles persist across 20Hz status packet ingestion", () => {
  const store = useRoverStore.getState();
  store.setShowBoxes(false);
  store.setShowCorridorGrid(false);
  store.setResolution("VGA");

  store.ingestStatusPacket(makePacket());

  const next = useRoverStore.getState();
  assert.equal(next.vision.showBoxes, false);
  assert.equal(next.vision.showCorridorGrid, false);
  assert.equal(next.vision.resolution, "VGA");
});
