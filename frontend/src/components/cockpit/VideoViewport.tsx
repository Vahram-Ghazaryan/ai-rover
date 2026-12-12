"use client";

import { memo, useState } from "react";
import { Eye, EyeOff, Grid3X3, Maximize2, RefreshCw, VideoOff } from "lucide-react";
import { useRoverStore } from "@/store/useRoverStore";

const DEFAULT_API_BASE = "http://localhost:8000";

const ViewportHeaderControls = memo(function ViewportHeaderControls({
  onRefreshStream,
}: {
  onRefreshStream: () => void;
}) {
  const showBoxes = useRoverStore((s) => s.vision.showBoxes);
  const showCorridorGrid = useRoverStore((s) => s.vision.showCorridorGrid);
  const resolution = useRoverStore((s) => s.vision.resolution);
  const setShowBoxes = useRoverStore((s) => s.setShowBoxes);
  const setShowCorridorGrid = useRoverStore((s) => s.setShowCorridorGrid);
  const setResolution = useRoverStore((s) => s.setResolution);

  return (
    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800/80 bg-slate-900/70 px-3 py-2">
      <div className="flex items-center gap-2">
        <span className="inline-block h-2 w-2 rounded-full bg-emerald-400" />
        <span className="text-xs font-semibold uppercase tracking-wider text-slate-200">
          OV2640 Live Feed
        </span>
        <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-400">
          {resolution === "QVGA" ? "320×240" : "640×480"}
        </span>
      </div>

      <div className="flex items-center gap-1.5">
        <button
          type="button"
          onClick={() => setShowBoxes(!showBoxes)}
          className={`flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs font-medium transition-colors ${
            showBoxes
              ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
              : "border-slate-700 bg-slate-800/70 text-slate-400 hover:text-slate-200"
          }`}
          title="Toggle YOLOv8 Bounding Boxes"
        >
          {showBoxes ? <Eye className="h-3.5 w-3.5" /> : <EyeOff className="h-3.5 w-3.5" />}
          <span>YOLO Boxes</span>
        </button>

        <button
          type="button"
          onClick={() => setShowCorridorGrid(!showCorridorGrid)}
          className={`flex items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs font-medium transition-colors ${
            showCorridorGrid
              ? "border-sky-500/40 bg-sky-500/15 text-sky-300"
              : "border-slate-700 bg-slate-800/70 text-slate-400 hover:text-slate-200"
          }`}
          title="Toggle Left / Center / Right Corridor Grid"
        >
          <Grid3X3 className="h-3.5 w-3.5" />
          <span>Corridor Grid</span>
        </button>

        <button
          type="button"
          onClick={() => setResolution(resolution === "QVGA" ? "VGA" : "QVGA")}
          className="flex items-center gap-1 rounded-md border border-slate-700 bg-slate-800/70 px-2.5 py-1 font-mono text-xs font-medium text-slate-300 transition-colors hover:border-slate-600 hover:text-white"
          title="Switch Camera Resolution (QVGA / VGA)"
        >
          <Maximize2 className="h-3 w-3" />
          <span>{resolution}</span>
        </button>

        <button
          type="button"
          onClick={onRefreshStream}
          className="rounded-md border border-slate-700 bg-slate-800/70 p-1 text-slate-400 transition-colors hover:text-slate-100"
          title="Reconnect Video Stream"
        >
          <RefreshCw className="h-3.5 w-3.5" />
        </button>
      </div>
    </div>
  );
});

const CorridorOverlay = memo(function CorridorOverlay() {
  const showCorridorGrid = useRoverStore((s) => s.vision.showCorridorGrid);
  if (!showCorridorGrid) return null;

  return (
    <div className="pointer-events-none absolute inset-0 select-none">
      {/* Left 33% / Center 34% / Right 33% sector dividers */}
      <div className="absolute bottom-0 left-[33.33%] top-0 w-px border-l border-dashed border-sky-400/50" />
      <div className="absolute bottom-0 left-[66.67%] top-0 w-px border-l border-dashed border-sky-400/50" />
      <div className="absolute left-2 top-2 rounded bg-slate-950/60 px-1.5 py-0.5 font-mono text-[10px] text-sky-300/80">
        LEFT
      </div>
      <div className="absolute left-1/2 top-2 -translate-x-1/2 rounded bg-slate-950/60 px-1.5 py-0.5 font-mono text-[10px] text-emerald-300/90">
        CENTER CORRIDOR
      </div>
      <div className="absolute right-2 top-2 rounded bg-slate-950/60 px-1.5 py-0.5 font-mono text-[10px] text-sky-300/80">
        RIGHT
      </div>
    </div>
  );
});

export const VideoViewport = memo(function VideoViewport() {
  const showBoxes = useRoverStore((s) => s.vision.showBoxes);
  const resolution = useRoverStore((s) => s.vision.resolution);
  const [streamNonce, setStreamNonce] = useState(0);
  const [streamError, setStreamError] = useState(false);

  const apiBase = process.env.NEXT_PUBLIC_API_BASE_URL || DEFAULT_API_BASE;
  const streamUrl = `${apiBase}/api/video/stream?overlay=${showBoxes ? "true" : "false"}&res=${resolution}&v=${streamNonce}`;

  const handleRefresh = () => {
    setStreamError(false);
    setStreamNonce((n) => n + 1);
  };

  return (
    <section className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-xl border border-slate-800/90 bg-slate-900/50 shadow-xl">
      <ViewportHeaderControls onRefreshStream={handleRefresh} />

      <div className="relative flex min-h-0 flex-1 items-center justify-center overflow-hidden bg-slate-950">
        {!streamError ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={streamUrl}
            alt="Rover OV2640 Live Video Stream"
            onError={() => setStreamError(true)}
            onLoad={() => setStreamError(false)}
            className="h-full w-full object-contain"
          />
        ) : (
          <div className="flex flex-col items-center gap-3 p-6 text-center">
            <div className="flex h-12 w-12 items-center justify-center rounded-full border border-slate-800 bg-slate-900 text-slate-500">
              <VideoOff className="h-6 w-6" />
            </div>
            <div>
              <p className="text-sm font-medium text-slate-300">Video Stream Unavailable</p>
              <p className="mt-0.5 text-xs text-slate-500">
                Waiting for FastAPI <code className="text-slate-400">/api/video/stream</code>
              </p>
            </div>
            <button
              type="button"
              onClick={handleRefresh}
              className="flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              <span>Retry Stream</span>
            </button>
          </div>
        )}

        <CorridorOverlay />
      </div>
    </section>
  );
});
