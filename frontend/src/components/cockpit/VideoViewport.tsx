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
    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 bg-white px-4 py-2.5">
      <div className="flex items-center gap-2.5">
        <span className="inline-block h-2.5 w-2.5 rounded-full bg-emerald-500 shadow-sm shadow-emerald-500/40" />
        <span className="text-xs font-bold uppercase tracking-wider text-slate-800">
          OV2640 Live Feed
        </span>
        <span className="rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 font-mono text-[10px] font-medium text-slate-500">
          {resolution === "QVGA" ? "320×240" : "640×480"}
        </span>
      </div>

      <div className="flex items-center gap-1.5">
        <button
          type="button"
          onClick={() => setShowBoxes(!showBoxes)}
          className={`flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition-all ${
            showBoxes
              ? "border-emerald-200 bg-emerald-50 text-emerald-700"
              : "border-slate-200 bg-slate-50 text-slate-500 hover:bg-slate-100 hover:text-slate-800"
          }`}
          title="Toggle YOLOv8 Bounding Boxes"
        >
          {showBoxes ? <Eye className="h-3.5 w-3.5" /> : <EyeOff className="h-3.5 w-3.5" />}
          <span>YOLO Boxes</span>
        </button>

        <button
          type="button"
          onClick={() => setShowCorridorGrid(!showCorridorGrid)}
          className={`flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition-all ${
            showCorridorGrid
              ? "border-sky-200 bg-sky-50 text-sky-700"
              : "border-slate-200 bg-slate-50 text-slate-500 hover:bg-slate-100 hover:text-slate-800"
          }`}
          title="Toggle Left / Center / Right Corridor Grid"
        >
          <Grid3X3 className="h-3.5 w-3.5" />
          <span>Corridor Grid</span>
        </button>

        <button
          type="button"
          onClick={() => setResolution(resolution === "QVGA" ? "VGA" : "QVGA")}
          className="flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 font-mono text-xs font-medium text-slate-600 transition-colors hover:bg-slate-100 hover:text-slate-900"
          title="Switch Camera Resolution (QVGA / VGA)"
        >
          <Maximize2 className="h-3 w-3" />
          <span>{resolution}</span>
        </button>

        <button
          type="button"
          onClick={onRefreshStream}
          className="rounded-lg border border-slate-200 bg-slate-50 p-1.5 text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-900"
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
      <div className="absolute bottom-0 left-[33.33%] top-0 w-px border-l border-dashed border-sky-300/60" />
      <div className="absolute bottom-0 left-[66.67%] top-0 w-px border-l border-dashed border-sky-300/60" />
      <div className="absolute left-2.5 top-2.5 rounded-md bg-white/85 px-2 py-0.5 font-mono text-[10px] font-semibold text-sky-700 shadow-sm backdrop-blur-sm">
        LEFT
      </div>
      <div className="absolute left-1/2 top-2.5 -translate-x-1/2 rounded-md bg-white/85 px-2 py-0.5 font-mono text-[10px] font-semibold text-emerald-700 shadow-sm backdrop-blur-sm">
        CENTER CORRIDOR
      </div>
      <div className="absolute right-2.5 top-2.5 rounded-md bg-white/85 px-2 py-0.5 font-mono text-[10px] font-semibold text-sky-700 shadow-sm backdrop-blur-sm">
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
    <section className="card-surface flex min-h-0 flex-1 flex-col overflow-hidden">
      <ViewportHeaderControls onRefreshStream={handleRefresh} />

      <div className="relative flex min-h-0 flex-1 items-center justify-center overflow-hidden bg-white">
        {!streamError ? (
          <div className="relative h-full max-h-full w-auto max-w-full aspect-[4/3]">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={streamUrl}
              alt="Rover OV2640 Live Video Stream"
              onError={() => setStreamError(true)}
              onLoad={() => setStreamError(false)}
              className="h-full w-full object-contain"
            />
            <CorridorOverlay />
          </div>
        ) : (
          <div className="flex flex-col items-center gap-3 p-6 text-center">
            <div className="flex h-12 w-12 items-center justify-center rounded-2xl border border-slate-200 bg-slate-50 text-slate-400">
              <VideoOff className="h-6 w-6" />
            </div>
            <div>
              <p className="text-sm font-semibold text-slate-700">Video Stream Unavailable</p>
              <p className="mt-0.5 text-xs text-slate-500">
                Waiting for FastAPI <code className="text-slate-700">/api/video/stream</code>
              </p>
            </div>
            <button
              type="button"
              onClick={handleRefresh}
              className="flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 shadow-sm transition-colors hover:bg-slate-50"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              <span>Retry Stream</span>
            </button>
          </div>
        )}
      </div>
    </section>
  );
});
