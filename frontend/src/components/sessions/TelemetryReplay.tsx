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
      return {
        series: [] as ChartPoint[],
        eventMarkers: [] as Array<{ timeLabel: string; label: string; severity: string }>,
      };
    }

    const t0 = new Date(telemetry[0].recorded_at).getTime();
    const points: ChartPoint[] = telemetry.map((pt) => {
      const elapsedSec = Math.max(0, (new Date(pt.recorded_at).getTime() - t0) / 1000);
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
      <div className="card-surface flex h-72 items-center justify-center text-sm text-slate-500">
        Loading telemetry replay charts...
      </div>
    );
  }

  if (series.length === 0) {
    return (
      <div className="card-surface flex h-64 items-center justify-center text-sm text-slate-400">
        No telemetry samples recorded for this session.
      </div>
    );
  }

  const tooltipStyle = {
    backgroundColor: "#ffffff",
    borderColor: "#e2e8f0",
    borderRadius: "10px",
    fontSize: "12px",
    color: "#0f172a",
    boxShadow: "0 4px 12px rgba(15, 23, 42, 0.08)",
  };

  return (
    <div className="flex flex-col gap-4">
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        {/* Chart 1: HC-SR04 Ultrasonic Distance + Safety Event Markers */}
        <div className="card-surface p-5">
          <div className="mb-3 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Radar className="h-4 w-4 text-emerald-600" />
              <h3 className="text-xs font-bold uppercase tracking-wider text-slate-800">
                HC-SR04 Ultrasonic Distance (cm)
              </h3>
            </div>
            <span className="rounded-md bg-slate-50 px-2 py-0.5 font-mono text-[11px] text-slate-500">
              {series.length} samples @ 4 Hz
            </span>
          </div>

          <div className="h-64 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={series} margin={{ top: 8, right: 12, left: -10, bottom: 0 }}>
                <defs>
                  <linearGradient id="distFill" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#10b981" stopOpacity={0.28} />
                    <stop offset="95%" stopColor="#10b981" stopOpacity={0.02} />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis
                  dataKey="timeLabel"
                  stroke="#cbd5e1"
                  tick={{ fontSize: 10, fill: "#64748b" }}
                  minTickGap={24}
                />
                <YAxis
                  stroke="#cbd5e1"
                  tick={{ fontSize: 10, fill: "#64748b" }}
                  domain={[0, "auto"]}
                />
                <Tooltip contentStyle={tooltipStyle} />
                <ReferenceLine
                  y={20}
                  stroke="#e11d48"
                  strokeDasharray="4 4"
                  label={{ value: "20cm", fill: "#e11d48", fontSize: 10, position: "insideTopLeft" }}
                />
                {eventMarkers.map((mk, idx) => (
                  <ReferenceLine
                    key={`${mk.timeLabel}-${idx}`}
                    x={mk.timeLabel}
                    stroke={mk.severity === "CRITICAL" ? "#e11d48" : "#d97706"}
                    strokeDasharray="3 3"
                    label={{
                      value: mk.label,
                      fill: mk.severity === "CRITICAL" ? "#e11d48" : "#d97706",
                      fontSize: 9,
                      position: "top",
                    }}
                  />
                ))}
                <Area
                  type="monotone"
                  dataKey="distance_cm"
                  name="Distance (cm)"
                  stroke="#059669"
                  strokeWidth={2}
                  fill="url(#distFill)"
                  isAnimationActive={false}
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>

        {/* Chart 2: Left vs Right Wheel Speed (TPS) */}
        <div className="card-surface p-5">
          <div className="mb-3 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Gauge className="h-4 w-4 text-sky-600" />
              <h3 className="text-xs font-bold uppercase tracking-wider text-slate-800">
                LM393 Wheel Sync (Left vs Right TPS)
              </h3>
            </div>
            <span className="rounded-md bg-slate-50 px-2 py-0.5 font-mono text-[11px] text-slate-500">
              PI Tracking
            </span>
          </div>

          <div className="h-64 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={series} margin={{ top: 8, right: 12, left: -10, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis
                  dataKey="timeLabel"
                  stroke="#cbd5e1"
                  tick={{ fontSize: 10, fill: "#64748b" }}
                  minTickGap={24}
                />
                <YAxis stroke="#cbd5e1" tick={{ fontSize: 10, fill: "#64748b" }} />
                <Tooltip contentStyle={tooltipStyle} />
                <Legend wrapperStyle={{ fontSize: "11px" }} />
                <Line
                  type="monotone"
                  dataKey="left_tps"
                  name="Left TPS"
                  stroke="#0284c7"
                  strokeWidth={2}
                  dot={false}
                  isAnimationActive={false}
                />
                <Line
                  type="monotone"
                  dataKey="right_tps"
                  name="Right TPS"
                  stroke="#d97706"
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
        <div className="card-surface p-5">
          <div className="mb-2.5 flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 text-amber-500" />
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-800">
              Safety Events ({safetyEvents.length})
            </h3>
          </div>
          <div className="flex flex-wrap gap-2">
            {safetyEvents.map((ev) => (
              <div
                key={ev.id}
                className={`rounded-xl border px-3 py-1.5 text-xs ${
                  ev.severity === "CRITICAL"
                    ? "border-rose-200 bg-rose-50 text-rose-700"
                    : ev.severity === "WARN"
                      ? "border-amber-200 bg-amber-50 text-amber-800"
                      : "border-slate-200 bg-slate-50 text-slate-700"
                }`}
              >
                <span className="font-mono font-semibold">{ev.event_type}</span>{" "}
                <span className="opacity-70">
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
