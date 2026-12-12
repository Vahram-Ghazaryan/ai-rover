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
    <section className="flex flex-col gap-2.5 rounded-xl border border-slate-800/90 bg-slate-900/50 p-3 shadow-xl">
      <div className="flex items-center justify-between">
        <span className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
          <FolderOutput className="h-3.5 w-3.5" />
          Dataset Recorder (10 Hz)
        </span>
        <span
          className={`rounded-full px-2 py-0.5 font-mono text-[10px] font-semibold ${
            enabled
              ? "animate-pulse bg-rose-500/20 text-rose-300"
              : "bg-slate-800 text-slate-400"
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
          className="min-w-0 flex-1 rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-200 placeholder:text-slate-600 focus:border-emerald-500/60 focus:outline-none disabled:opacity-60"
        />

        <button
          type="button"
          onClick={() => sendRecorderToggle(!enabled, sessionTag)}
          className={`flex shrink-0 items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-bold uppercase tracking-wider transition-all ${
            enabled
              ? "border-rose-500/60 bg-rose-600/90 text-white hover:bg-rose-500"
              : "border-emerald-500/40 bg-emerald-500/15 text-emerald-300 hover:bg-emerald-500/25"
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

      <div className="flex items-center justify-between text-[11px] text-slate-500">
        <span>JPEG + JSONL synchronized</span>
        <Link
          href="/sessions"
          className="flex items-center gap-1 font-medium text-emerald-400 hover:text-emerald-300"
        >
          <span>Inspect Sessions</span>
          <ExternalLink className="h-3 w-3" />
        </Link>
      </div>
    </section>
  );
});
