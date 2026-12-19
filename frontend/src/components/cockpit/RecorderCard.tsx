"use client";

import Link from "next/link";
import { memo } from "react";
import { CircleDot, ExternalLink, FolderOutput, Square } from "lucide-react";
import { useRoverStore } from "@/store/useRoverStore";

export const RecorderCard = memo(function RecorderCard() {
  const enabled = useRoverStore((s) => s.recorder.enabled);
  const sessionTag = useRoverStore((s) => s.recorder.sessionTag);
  const recordedFrames = useRoverStore((s) => s.recorder.recordedFrames);
  const setRecorderTag = useRoverStore((s) => s.setRecorderTag);
  const sendRecorderToggle = useRoverStore((s) => s.sendRecorderToggle);

  return (
    <section className="card-surface flex flex-col gap-2.5 p-3.5">
      <div className="flex items-center justify-between">
        <span className="flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-slate-500">
          <FolderOutput className="h-3.5 w-3.5 text-slate-400" />
          Dataset Recorder (10 Hz)
        </span>
        <span
          className={`rounded-full border px-2 py-0.5 font-mono text-[10px] font-semibold ${
            enabled
              ? "animate-pulse border-rose-200 bg-rose-50 text-rose-700"
              : "border-slate-200 bg-slate-50 text-slate-500"
          }`}
        >
          {recordedFrames} samples
        </span>
      </div>

      <div className="flex gap-2">
        <input
          type="text"
          value={sessionTag}
          onChange={(e) => setRecorderTag(e.target.value)}
          disabled={enabled}
          placeholder="session_tag"
          aria-label="Recording session tag"
          className="min-w-0 flex-1 rounded-xl border border-slate-200 bg-slate-50 px-3 py-1.5 font-mono text-xs text-slate-800 placeholder:text-slate-400 focus:border-emerald-400 focus:bg-white focus:outline-none disabled:opacity-60"
        />

        <button
          type="button"
          onClick={() => sendRecorderToggle(!enabled, sessionTag)}
          className={`flex shrink-0 items-center gap-1.5 rounded-xl border px-3.5 py-1.5 text-xs font-bold uppercase tracking-wider transition-all ${
            enabled
              ? "border-rose-600 bg-rose-600 text-white shadow-sm hover:bg-rose-700"
              : "border-emerald-200 bg-emerald-50 text-emerald-700 hover:bg-emerald-100"
          }`}
        >
          {enabled ? (
            <>
              <Square className="h-3 w-3 fill-current" />
              <span>STOP</span>
            </>
          ) : (
            <>
              <CircleDot className="h-3.5 w-3.5" />
              <span>REC</span>
            </>
          )}
        </button>
      </div>

      <div className="flex items-center justify-between text-[11px] text-slate-400">
        <span>JPEG + JSONL synchronized</span>
        <Link
          href="/sessions"
          className="flex items-center gap-1 font-semibold text-emerald-600 hover:text-emerald-700"
        >
          <span>Inspect Sessions</span>
          <ExternalLink className="h-3 w-3" />
        </Link>
      </div>
    </section>
  );
});
