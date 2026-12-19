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
        <span className="flex items-center gap-1.5 text-xs font-semibold text-zinc-700">
          <FolderOutput className="h-3.5 w-3.5 text-zinc-400" />
          Dataset Recorder (10 Hz)
        </span>
        <span
          className={`rounded border px-1.5 py-0.5 font-mono text-[10px] font-medium tabular-nums ${
            enabled
              ? "animate-pulse border-rose-200 bg-rose-50 text-rose-700"
              : "border-zinc-200 bg-zinc-50 text-zinc-500"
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
          className="min-w-0 flex-1 rounded-md border border-zinc-200 bg-zinc-50 px-2.5 py-1.5 font-mono text-xs text-zinc-800 placeholder:text-zinc-400 focus:border-zinc-400 focus:bg-white focus:outline-none disabled:opacity-60"
        />

        <button
          type="button"
          onClick={() => sendRecorderToggle(!enabled, sessionTag)}
          className={`flex shrink-0 items-center gap-1.5 rounded-md border px-3 py-1.5 text-xs font-semibold transition-colors ${
            enabled
              ? "border-rose-700 bg-rose-600 text-white hover:bg-rose-700"
              : "border-zinc-900 bg-zinc-900 text-white hover:bg-zinc-800"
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

      <div className="flex items-center justify-between text-[11px] text-zinc-400">
        <span>JPEG + JSONL synced</span>
        <Link
          href="/sessions"
          className="flex items-center gap-1 font-medium text-zinc-700 hover:text-zinc-950"
        >
          <span>Inspect Sessions</span>
          <ExternalLink className="h-3 w-3" />
        </Link>
      </div>
    </section>
  );
});
