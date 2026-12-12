"use client";

import { memo } from "react";
import { AlertTriangle, Compass, Radar, ShieldAlert } from "lucide-react";
import { useRoverStore } from "@/store/useRoverStore";

const UltrasonicGauge = memo(function UltrasonicGauge() {
  const distanceCm = useRoverStore((s) => s.telemetry.distanceCm);
  const emergencyStop = useRoverStore((s) => s.telemetry.emergencyStop);

  const isBrake = emergencyStop || (distanceCm > 0 && distanceCm < 15.0);
  const isDanger = distanceCm > 0 && distanceCm < 20.0;
  const isCaution = distanceCm >= 20.0 && distanceCm <= 50.0;

  let barColor = "bg-emerald-500";
  let textColor = "text-emerald-300";
  if (isDanger) {
    barColor = "bg-rose-500";
    textColor = "text-rose-300";
  } else if (isCaution) {
    barColor = "bg-amber-400";
    textColor = "text-amber-300";
  }

  // Cap bar visualization at 200 cm for clear indoor sensitivity
  const fillPct = Math.max(2, Math.min(100, (distanceCm / 200) * 100));

  return (
    <div className="flex flex-col justify-between rounded-lg border border-slate-800/80 bg-slate-950/70 p-2.5">
      <div className="flex items-center justify-between gap-2">
        <span className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
          <Radar className="h-3.5 w-3.5 text-slate-500" />
          HC-SR04 Range
        </span>
        {isBrake && (
          <span
            data-testid="obstacle-brake-badge"
            className="flex animate-pulse items-center gap-1 rounded bg-rose-600 px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wider text-white"
          >
            <AlertTriangle className="h-3 w-3" />
            OBSTACLE BRAKE
          </span>
        )}
      </div>

      <div className="my-1 flex items-baseline gap-1.5">
        <span className={`font-mono text-2xl font-bold ${textColor}`}>
          {distanceCm.toFixed(1)}
        </span>
        <span className="font-mono text-xs text-slate-500">cm</span>
      </div>

      <div className="h-2 w-full overflow-hidden rounded-full bg-slate-800">
        <div
          className={`h-full rounded-full transition-all duration-100 ${barColor}`}
          style={{ width: `${fillPct}%` }}
        />
      </div>
    </div>
  );
});

const OdometryReadout = memo(function OdometryReadout() {
  const distanceMeters = useRoverStore((s) => s.telemetry.distanceMeters);
  const leftTicks = useRoverStore((s) => s.telemetry.leftTicks);
  const rightTicks = useRoverStore((s) => s.telemetry.rightTicks);
  const leftTps = useRoverStore((s) => s.telemetry.leftTps);
  const rightTps = useRoverStore((s) => s.telemetry.rightTps);

  return (
    <div className="flex flex-col justify-between rounded-lg border border-slate-800/80 bg-slate-950/70 p-2.5">
      <div className="flex items-center justify-between">
        <span className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
          <Compass className="h-3.5 w-3.5 text-slate-500" />
          LM393 Odometry
        </span>
        <span className="font-mono text-[10px] text-slate-500">
          L:{leftTicks} / R:{rightTicks}
        </span>
      </div>

      <div className="my-1 flex items-baseline gap-1.5">
        <span className="font-mono text-2xl font-bold text-slate-100">
          {distanceMeters.toFixed(2)}
        </span>
        <span className="font-mono text-xs text-slate-500">m</span>
      </div>

      <div className="flex items-center justify-between font-mono text-[11px]">
        <span className="text-emerald-400">L: {leftTps.toFixed(1)} tps</span>
        <span className="text-sky-400">R: {rightTps.toFixed(1)} tps</span>
      </div>
    </div>
  );
});

function buildSparklinePath(
  values: number[],
  width: number,
  height: number,
  maxVal: number
): string {
  if (values.length < 2) return "";
  const stepX = width / Math.max(1, values.length - 1);
  return values
    .map((v, idx) => {
      const x = (idx * stepX).toFixed(1);
      const norm = Math.max(0, Math.min(1, v / maxVal));
      const y = (height - norm * (height - 4) - 2).toFixed(1);
      return `${idx === 0 ? "M" : "L"}${x},${y}`;
    })
    .join(" ");
}

const WheelSyncSparkline = memo(function WheelSyncSparkline() {
  const history = useRoverStore((s) => s.telemetryHistory);

  const width = 260;
  const height = 56;
  const leftVals = history.map((p) => p.left_tps);
  const rightVals = history.map((p) => p.right_tps);
  const maxTps = Math.max(40, ...leftVals, ...rightVals);

  const leftPath = buildSparklinePath(leftVals, width, height, maxTps);
  const rightPath = buildSparklinePath(rightVals, width, height, maxTps);

  return (
    <div className="flex flex-col justify-between rounded-lg border border-slate-800/80 bg-slate-950/70 p-2.5">
      <div className="flex items-center justify-between text-[11px]">
        <span className="font-semibold uppercase tracking-wider text-slate-400">
          15s Wheel Sync (TPS)
        </span>
        <div className="flex items-center gap-2 font-mono text-[10px]">
          <span className="flex items-center gap-1 text-emerald-400">
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />L
          </span>
          <span className="flex items-center gap-1 text-sky-400">
            <span className="h-1.5 w-1.5 rounded-full bg-sky-400" />R
          </span>
        </div>
      </div>

      <svg
        viewBox={`0 0 ${width} ${height}`}
        preserveAspectRatio="none"
        className="mt-1 h-14 w-full overflow-visible"
      >
        <line x1="0" y1={height / 2} x2={width} y2={height / 2} stroke="#1e293b" strokeWidth="1" />
        {leftPath && (
          <path d={leftPath} fill="none" stroke="#34d399" strokeWidth="1.75" />
        )}
        {rightPath && (
          <path d={rightPath} fill="none" stroke="#38bdf8" strokeWidth="1.75" strokeDasharray="3 2" />
        )}
      </svg>
    </div>
  );
});

const SafetyEventsTicker = memo(function SafetyEventsTicker() {
  const events = useRoverStore((s) => s.safetyEvents);

  return (
    <div className="flex flex-col rounded-lg border border-slate-800/80 bg-slate-950/70 p-2.5">
      <div className="mb-1 flex items-center justify-between">
        <span className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
          <ShieldAlert className="h-3.5 w-3.5 text-slate-500" />
          Safety Events
        </span>
        <span className="font-mono text-[10px] text-slate-500">{events.length}</span>
      </div>

      <div className="flex-1 space-y-1 overflow-y-auto pr-1 font-mono text-[11px]">
        {events.length === 0 ? (
          <div className="text-slate-600">No safety events recorded.</div>
        ) : (
          events.slice(0, 8).map((evt) => {
            const color =
              evt.severity === "critical"
                ? "text-rose-400"
                : evt.severity === "warning"
                  ? "text-amber-300"
                  : "text-slate-400";
            const timeStr = new Date(evt.ts).toLocaleTimeString([], {
              hour12: false,
              hour: "2-digit",
              minute: "2-digit",
              second: "2-digit",
            });
            return (
              <div key={evt.id} className={`truncate ${color}`}>
                <span className="text-slate-600">[{timeStr}] </span>
                <span>{evt.message}</span>
              </div>
            );
          })
        )}
      </div>
    </div>
  );
});

export const TelemetryStrip = memo(function TelemetryStrip() {
  return (
    <section className="grid h-28 shrink-0 grid-cols-1 gap-3 border-t border-slate-800/90 bg-slate-900/40 px-3 py-2 sm:grid-cols-2 lg:grid-cols-4">
      <UltrasonicGauge />
      <OdometryReadout />
      <WheelSyncSparkline />
      <SafetyEventsTicker />
    </section>
  );
});
