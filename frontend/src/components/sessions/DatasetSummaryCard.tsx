"use client";

import { useMemo } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { FolderOpen } from "lucide-react";
import { DatasetSummary } from "@/lib/api";

interface DatasetSummaryCardProps {
  datasetPath: string | null;
  summary: DatasetSummary | null;
}

const ACTION_COLORS: Record<string, string> = {
  forward: "#10b981",
  left: "#38bdf8",
  right: "#818cf8",
  backward: "#f59e0b",
  stop: "#64748b",
};

export function DatasetSummaryCard({ datasetPath, summary }: DatasetSummaryCardProps) {
  const chartData = useMemo(() => {
    if (!summary) return [];
    return ["forward", "left", "right", "backward", "stop"].map((action) => ({
      action: action.toUpperCase(),
      key: action,
      count: summary.action_counts[action] ?? 0,
      pct: summary.action_percentages[action] ?? 0,
    }));
  }, [summary]);

  if (!datasetPath || !summary) {
    return (
      <div className="rounded-xl border border-slate-800/90 bg-slate-900/60 p-4 text-xs text-slate-500">
        No recorded JPEG/JSONL dataset attached to this session.
      </div>
    );
  }

  return (
    <div className="rounded-xl border border-slate-800/90 bg-slate-900/60 p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <FolderOpen className="h-4 w-4 text-amber-400" />
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
            Dataset Action Distribution
          </h3>
        </div>
        <div className="flex items-center gap-3 text-xs">
          <code className="rounded bg-slate-950 px-2 py-0.5 font-mono text-[11px] text-slate-300">
            {datasetPath}
          </code>
          <span className="font-mono font-semibold text-emerald-400">
            {summary.total_samples} samples
          </span>
        </div>
      </div>

      <div className="h-48 w-full">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={chartData} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
            <XAxis dataKey="action" stroke="#64748b" tick={{ fontSize: 10, fill: "#94a3b8" }} />
            <YAxis
              stroke="#64748b"
              tick={{ fontSize: 10, fill: "#94a3b8" }}
              unit="%"
              domain={[0, 100]}
            />
            <Tooltip
              formatter={(value: number, _name, props) => [
                `${value}% (${props?.payload?.count ?? 0} frames)`,
                "Share",
              ]}
              contentStyle={{
                backgroundColor: "#0f172a",
                borderColor: "#334155",
                borderRadius: "8px",
                fontSize: "12px",
                color: "#e2e8f0",
              }}
            />
            <Bar dataKey="pct" radius={[4, 4, 0, 0]} isAnimationActive={false}>
              {chartData.map((entry) => (
                <Cell
                  key={entry.key}
                  fill={ACTION_COLORS[entry.key] || "#38bdf8"}
                />
              ))}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
