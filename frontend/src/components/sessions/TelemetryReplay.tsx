"use client";

import { useMemo } from "react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { AlertTriangle, Gauge, Radar } from "lucide-react";
import { SafetyEventItem, TelemetryPoint } from "@/lib/api";

interface TelemetryReplayProps {
  telemetry: TelemetryPoint[];
  safetyEvents: SafetyEventItem[];
  loading: boolean;
}

interface ChartPoint {
  timeSec: number;
  timeLabel: string;
  distance_cm: number;
  left_tps: number;
  right_tps: number;
  cmd_direction: string;
  cmd_speed: number;
  emergency_stop: boolean;
}

export function TelemetryReplay({
  telemetry,
  safetyEvents,
  loading,
}: TelemetryReplayProps) {
  const { series, eventMarkers } = useMemo(() => {
    if (telemetry.length === 0) {
      return { series: [] as ChartPoint[], eventMarkers: [] as Array<{ timeLabel: string; label: string; severity: string }> };
    }

    const t0 = new Date(telemetry[0].recorded_at).getTime();
    const points: ChartPoint[] = telemetry.map((pt) => {
      const elapsedSec = Math.max(
        0,
        (new Date(pt.recorded_at).getTime() - t0) / 1000,
      );
      return {
        timeSec: Number(elapsedSec.toFixed(2)),
        timeLabel: `${elapsedSec.toFixed(1)}s`,
        distance_cm: Number(pt.distance_cm.toFixed(1)),
        left_tps: Number(pt.left_tps.toFixed(1)),
        right_tps: Number(pt.right_tps.toFixed(1)),
        cmd_direction: pt.cmd_direction,
        cmd_speed: pt.cmd_speed,
        emergency_stop: pt.emergency_stop,
      };
    });

    const markers = safetyEvents.map((ev) => {
      const evSec = Math.max(0, (new Date(ev.occurred_at).getTime() - t0) / 1000);
      // Snap to nearest telemetry timeLabel so Recharts categorical XAxis renders ReferenceLine
      let nearest = points[0].timeLabel;
      let bestDiff = Infinity;
      for (const p of points) {
        const diff = Math.abs(p.timeSec - evSec);
        if (diff < bestDiff) {
          bestDiff = diff;
          nearest = p.timeLabel;
        }
      }
      return {
        timeLabel: nearest,
        label: ev.event_type,
        severity: ev.severity,
      };
    });

    return { series: points, eventMarkers: markers };
  }, [telemetry, safetyEvents]);

  if (loading) {
    return (
      <div className="flex h-72 items-center justify-center rounded-xl border border-slate-800 bg-slate-900/50 text-sm text-slate-400">
        Loading telemetry replay charts...
      </div>
    );
  }

  if (series.length === 0) {
    return (
      <div className="flex h-64 items-center justify-center rounded-xl border border-slate-800 bg-slate-900/50 text-sm text-slate-500">
        No telemetry samples recorded for this session.
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        {/* Chart 1: HC-SR04 Ultrasonic Distance + Safety Event Markers */}
        <div className="rounded-xl border border-slate-800/90 bg-slate-900/60 p-4">
          <div className="mb-3 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Radar className="h-4 w-4 text-emerald-400" />
              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
                HC-SR04 Ultrasonic Distance (cm)
              </h3>
            </div>
            <span className="font-mono text-[11px] text-slate-400">
              {series.length} samples @ 4 Hz
            </span>
          </div>

          <div className="h-64 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={series} margin={{ top: 8, right: 12, left: -10, bottom: 0 }}>
                <defs>
                  <linearGradient id="distFill" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#10b981" stopOpacity={0.35} />
                    <stop offset="95%" stopColor="#10b981" stopOpacity={0.02} />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis
                  dataKey="timeLabel"
                  stroke="#64748b"
                  tick={{ fontSize: 10, fill: "#94a3b8" }}
                  minTickGap={24}
                />
                <YAxis
                  stroke="#64748b"
                  tick={{ fontSize: 10, fill: "#94a3b8" }}
                  domain={[0, "auto"]}
                />
                <Tooltip
                  contentStyle={{
                    backgroundColor: "#0f172a",
                    borderColor: "#334155",
                    borderRadius: "8px",
                    fontSize: "12px",
                    color: "#e2e8f0",
                  }}
                />
                <ReferenceLine
                  y={20}
                  stroke="#f43f5e"
                  strokeDasharray="4 4"
                  label={{ value: "20cm", fill: "#fb7185", fontSize: 10, position: "insideTopLeft" }}
                />
                {eventMarkers.map((mk, idx) => (
                  <ReferenceLine
                    key={`${mk.timeLabel}-${idx}`}
                    x={mk.timeLabel}
                    stroke={mk.severity === "CRITICAL" ? "#f43f5e" : "#f59e0b"}
                    strokeDasharray="3 3"
                    label={{
                      value: mk.label,
                      fill: mk.severity === "CRITICAL" ? "#fb7185" : "#fbbf24",
                      fontSize: 9,
                      position: "top",
                    }}
                  />
                ))}
                <Area
                  type="monotone"
                  dataKey="distance_cm"
                  name="Distance (cm)"
                  stroke="#10b981"
                  strokeWidth={2}
                  fill="url(#distFill)"
                  isAnimationActive={false}
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>

        {/* Chart 2: Left vs Right Wheel Speed (TPS) */}
        <div className="rounded-xl border border-slate-800/90 bg-slate-900/60 p-4">
          <div className="mb-3 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Gauge className="h-4 w-4 text-sky-400" />
              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
                LM393 Wheel Sync (Left vs Right TPS)
              </h3>
            </div>
            <span className="font-mono text-[11px] text-slate-400">PI Tracking</span>
          </div>

          <div className="h-64 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={series} margin={{ top: 8, right: 12, left: -10, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis
                  dataKey="timeLabel"
                  stroke="#64748b"
                  tick={{ fontSize: 10, fill: "#94a3b8" }}
                  minTickGap={24}
                />
                <YAxis stroke="#64748b" tick={{ fontSize: 10, fill: "#94a3b8" }} />
                <Tooltip
                  contentStyle={{
                    backgroundColor: "#0f172a",
                    borderColor: "#334155",
                    borderRadius: "8px",
                    fontSize: "12px",
                    color: "#e2e8f0",
                  }}
                />
                <Legend wrapperStyle={{ fontSize: "11px" }} />
                <Line
                  type="monotone"
                  dataKey="left_tps"
                  name="Left TPS"
                  stroke="#38bdf8"
                  strokeWidth={2}
                  dot={false}
                  isAnimationActive={false}
                />
                <Line
                  type="monotone"
                  dataKey="right_tps"
                  name="Right TPS"
                  stroke="#f59e0b"
                  strokeWidth={2}
                  dot={false}
                  isAnimationActive={false}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      {/* Safety Events Log */}
      {safetyEvents.length > 0 && (
        <div className="rounded-xl border border-slate-800/90 bg-slate-900/60 p-4">
          <div className="mb-2 flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 text-amber-400" />
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
              Safety Events ({safetyEvents.length})
            </h3>
          </div>
          <div className="flex flex-wrap gap-2">
            {safetyEvents.map((ev) => (
              <div
                key={ev.id}
                className={`rounded-lg border px-2.5 py-1.5 text-xs ${
                  ev.severity === "CRITICAL"
                    ? "border-rose-500/40 bg-rose-500/10 text-rose-200"
                    : ev.severity === "WARN"
                      ? "border-amber-500/40 bg-amber-500/10 text-amber-200"
                      : "border-slate-700 bg-slate-800/70 text-slate-300"
                }`}
              >
                <span className="font-mono font-semibold">{ev.event_type}</span>{" "}
                <span className="text-slate-400">
                  {new Date(ev.occurred_at).toLocaleTimeString()}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
