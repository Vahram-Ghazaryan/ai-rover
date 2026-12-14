"use client";

import { useState } from "react";
import { ChevronLeft, ChevronRight, Database, Trash2 } from "lucide-react";
import { SessionItem } from "@/lib/api";

interface SessionTableProps {
  sessions: SessionItem[];
  total: number;
  limit: number;
  offset: number;
  selectedId: string | null;
  modelNamesById: Record<string, string>;
  loading: boolean;
  onSelect: (session: SessionItem) => void;
  onPageChange: (nextOffset: number) => void;
  onDelete: (sessionId: string, deleteFiles: boolean) => Promise<void>;
}

const MODE_BADGE: Record<string, string> = {
  STOP: "border-slate-700 bg-slate-800 text-slate-300",
  MANUAL: "border-sky-500/40 bg-sky-500/15 text-sky-300",
  AUTO_RULE: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300",
  AUTO_CNN: "border-violet-500/40 bg-violet-500/15 text-violet-300",
  AUTO_RL: "border-amber-500/40 bg-amber-500/15 text-amber-300",
};

function formatDuration(startedAt: string | null, endedAt: string | null): string {
  if (!startedAt) return "--";
  const start = new Date(startedAt).getTime();
  const end = endedAt ? new Date(endedAt).getTime() : Date.now();
  if (Number.isNaN(start) || Number.isNaN(end) || end < start) return "--";
  const sec = Math.floor((end - start) / 1000);
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

function formatStartTime(iso: string | null): string {
  if (!iso) return "--";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, {
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

export function SessionTable({
  sessions,
  total,
  limit,
  offset,
  selectedId,
  modelNamesById,
  loading,
  onSelect,
  onPageChange,
  onDelete,
}: SessionTableProps) {
  const [deleteFiles, setDeleteFiles] = useState(true);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  const handleDelete = async (e: React.MouseEvent, sessionId: string) => {
    e.stopPropagation();
    setDeletingId(sessionId);
    try {
      await onDelete(sessionId, deleteFiles);
    } finally {
      setDeletingId(null);
    }
  };

  const page = Math.floor(offset / limit) + 1;
  const totalPages = Math.max(1, Math.ceil(total / limit));

  return (
    <div className="flex flex-col overflow-hidden rounded-xl border border-slate-800/90 bg-slate-900/60">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 px-4 py-3">
        <div className="flex items-center gap-2">
          <Database className="h-4 w-4 text-sky-400" />
          <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-200">
            Mission History ({total})
          </h2>
        </div>

        <label className="flex cursor-pointer items-center gap-2 text-xs text-slate-400">
          <input
            type="checkbox"
            checked={deleteFiles}
            onChange={(e) => setDeleteFiles(e.target.checked)}
            className="h-3.5 w-3.5 rounded border-slate-700 bg-slate-950 text-rose-500 focus:ring-rose-500/40"
          />
          <span>Also delete disk dataset files on delete</span>
        </label>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-slate-800/80 bg-slate-950/60 text-[11px] uppercase tracking-wider text-slate-400">
            <tr>
              <th className="px-4 py-2.5 font-medium">Session</th>
              <th className="px-3 py-2.5 font-medium">Started</th>
              <th className="px-3 py-2.5 font-medium">Duration</th>
              <th className="px-3 py-2.5 font-medium">Mode</th>
              <th className="px-3 py-2.5 font-medium">Model</th>
              <th className="px-3 py-2.5 font-medium text-right">Distance</th>
              <th className="px-3 py-2.5 font-medium text-right">E-Stops</th>
              <th className="px-3 py-2.5 font-medium text-right">Frames</th>
              <th className="px-3 py-2.5 font-medium text-right">Action</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800/60">
            {loading && sessions.length === 0 ? (
              <tr>
                <td colSpan={9} className="px-4 py-8 text-center text-slate-500">
                  Loading sessions...
                </td>
              </tr>
            ) : sessions.length === 0 ? (
              <tr>
                <td colSpan={9} className="px-4 py-8 text-center text-slate-500">
                  No driving sessions recorded yet. Start a run from the Live Cockpit or API.
                </td>
              </tr>
            ) : (
              sessions.map((s) => {
                const isSelected = s.id === selectedId;
                const modeClass =
                  MODE_BADGE[s.mode] || "border-slate-700 bg-slate-800 text-slate-300";
                const modelName = s.active_model_id
                  ? modelNamesById[s.active_model_id] || "Custom"
                  : "--";

                return (
                  <tr
                    key={s.id}
                    onClick={() => onSelect(s)}
                    className={`cursor-pointer transition-colors ${
                      isSelected
                        ? "bg-sky-500/10 hover:bg-sky-500/15"
                        : "hover:bg-slate-800/40"
                    }`}
                  >
                    <td className="px-4 py-2.5 font-medium text-slate-100">
                      <div className="flex items-center gap-2">
                        <span
                          className={`h-2 w-2 rounded-full ${
                            s.ended_at ? "bg-slate-500" : "bg-emerald-400 animate-pulse"
                          }`}
                        />
                        <span className="max-w-[180px] truncate">{s.name}</span>
                      </div>
                    </td>
                    <td className="px-3 py-2.5 font-mono text-slate-400">
                      {formatStartTime(s.started_at)}
                    </td>
                    <td className="px-3 py-2.5 font-mono text-slate-300">
                      {formatDuration(s.started_at, s.ended_at)}
                    </td>
                    <td className="px-3 py-2.5">
                      <span
                        className={`inline-block rounded-full border px-2 py-0.5 text-[10px] font-semibold ${modeClass}`}
                      >
                        {s.mode}
                      </span>
                    </td>
                    <td className="px-3 py-2.5 text-slate-400">{modelName}</td>
                    <td className="px-3 py-2.5 text-right font-mono text-slate-200">
                      {s.total_distance_m.toFixed(2)} m
                    </td>
                    <td className="px-3 py-2.5 text-right font-mono">
                      <span
                        className={
                          s.collision_estop_count > 0 ? "text-rose-400 font-semibold" : "text-slate-400"
                        }
                      >
                        {s.collision_estop_count}
                      </span>
                    </td>
                    <td className="px-3 py-2.5 text-right font-mono text-slate-300">
                      {s.recorded_frames}
                    </td>
                    <td className="px-3 py-2.5 text-right">
                      <button
                        type="button"
                        disabled={deletingId === s.id}
                        onClick={(e) => handleDelete(e, s.id)}
                        className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-800/70 px-2 py-1 text-[11px] text-slate-300 transition-colors hover:border-rose-500/50 hover:bg-rose-500/15 hover:text-rose-300 disabled:opacity-50"
                        title="Delete Session"
                      >
                        <Trash2 className="h-3 w-3" />
                      </button>
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      <div className="flex items-center justify-between border-t border-slate-800 px-4 py-2.5 text-xs text-slate-400">
        <span>
          Page <strong className="text-slate-200">{page}</strong> of{" "}
          <strong className="text-slate-200">{totalPages}</strong>
        </span>
        <div className="flex items-center gap-1.5">
          <button
            type="button"
            disabled={offset === 0}
            onClick={() => onPageChange(Math.max(0, offset - limit))}
            className="flex items-center gap-1 rounded border border-slate-700 bg-slate-800/70 px-2.5 py-1 text-slate-300 hover:bg-slate-700 disabled:opacity-40"
          >
            <ChevronLeft className="h-3.5 w-3.5" />
            <span>Prev</span>
          </button>
          <button
            type="button"
            disabled={offset + limit >= total}
            onClick={() => onPageChange(offset + limit)}
            className="flex items-center gap-1 rounded border border-slate-700 bg-slate-800/70 px-2.5 py-1 text-slate-300 hover:bg-slate-700 disabled:opacity-40"
          >
            <span>Next</span>
            <ChevronRight className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    </div>
  );
}
