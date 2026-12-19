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
  left: "#0ea5e9",
  right: "#6366f1",
  backward: "#f59e0b",
  stop: "#94a3b8",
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
      <div className="card-surface p-5 text-xs text-slate-400">
        No recorded JPEG/JSONL dataset attached to this session.
      </div>
    );
  }

  return (
    <div className="card-surface p-5">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <FolderOpen className="h-4 w-4 text-amber-500" />
          <h3 className="text-xs font-bold uppercase tracking-wider text-slate-800">
            Dataset Action Distribution
          </h3>
        </div>
        <div className="flex items-center gap-3 text-xs">
          <code className="rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 font-mono text-[11px] text-slate-600">
            {datasetPath}
          </code>
          <span className="font-mono font-semibold text-emerald-600">
            {summary.total_samples} samples
          </span>
        </div>
      </div>

      <div className="h-48 w-full">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={chartData} margin={{ top: 8, right: 12, left: -12, bottom: 0 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
            <XAxis dataKey="action" stroke="#cbd5e1" tick={{ fontSize: 10, fill: "#64748b" }} />
            <YAxis
              stroke="#cbd5e1"
              tick={{ fontSize: 10, fill: "#64748b" }}
              unit="%"
              domain={[0, 100]}
            />
            <Tooltip
              formatter={(value: number, _name, props) => [
                `${value}% (${props?.payload?.count ?? 0} frames)`,
                "Share",
              ]}
              contentStyle={{
                backgroundColor: "#ffffff",
                borderColor: "#e2e8f0",
                borderRadius: "10px",
                fontSize: "12px",
                color: "#0f172a",
                boxShadow: "0 4px 12px rgba(15, 23, 42, 0.08)",
              }}
            />
            <Bar dataKey="pct" radius={[6, 6, 0, 0]} isAnimationActive={false}>
              {chartData.map((entry) => (
                <Cell key={entry.key} fill={ACTION_COLORS[entry.key] || "#0ea5e9"} />
              ))}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
