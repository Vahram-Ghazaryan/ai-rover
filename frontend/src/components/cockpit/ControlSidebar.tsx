"use client";

import { memo } from "react";
import {
  ArrowDown,
  ArrowLeft,
  ArrowRight,
  ArrowUp,
  Bot,
  Brain,
  Gamepad2,
  Gauge,
  Octagon,
  Sparkles,
  Square,
} from "lucide-react";
import { DriveDirection, NavigationMode, useRoverStore } from "@/store/useRoverStore";

const MODE_OPTIONS: {
  id: NavigationMode;
  label: string;
  sub: string;
  icon: typeof Octagon;
}[] = [
  { id: "STOP", label: "STOP", sub: "Motors Idle", icon: Octagon },
  { id: "MANUAL", label: "MANUAL (WASD)", sub: "Operator Drive", icon: Gamepad2 },
  { id: "AUTO_RULE", label: "AUTO: YOLOv8 + Sonar", sub: "Phase 1 Fusion", icon: Bot },
  { id: "AUTO_CNN", label: "AUTO: CNN", sub: "Phase 2 Behavioral", icon: Brain },
  { id: "AUTO_RL", label: "AUTO: RL", sub: "Phase 3 PPO/DQN", icon: Sparkles },
];

export const ControlSidebar = memo(function ControlSidebar() {
  const mode = useRoverStore((s) => s.control.mode);
  const maxThrottle = useRoverStore((s) => s.control.maxThrottle);
  const activeKeys = useRoverStore((s) => s.control.activeKeys);
  const cmdDirection = useRoverStore((s) => s.control.cmdDirection);
  const sendMode = useRoverStore((s) => s.sendMode);
  const setMaxThrottle = useRoverStore((s) => s.setMaxThrottle);
  const sendManualInput = useRoverStore((s) => s.sendManualInput);

  const handlePadPress = (dir: DriveDirection) => {
    if (mode !== "MANUAL") {
      sendMode("MANUAL");
    }
    sendManualInput(dir, dir === "stop" ? 0 : maxThrottle);
  };

  const handlePadRelease = () => {
    if (mode === "MANUAL") {
      sendManualInput("stop", 0);
    }
  };

  const isKeyHighlighted = (dir: DriveDirection) =>
    activeKeys.includes(dir) || (mode === "MANUAL" && cmdDirection === dir);

  return (
    <section className="card-surface flex flex-col gap-3.5 p-3.5">
      {/* Mode Switcher */}
      <div>
        <div className="mb-2 flex items-center justify-between">
          <span className="text-xs font-semibold text-zinc-700">Navigation Mode</span>
          <span className="rounded border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 font-mono text-[10px] font-medium text-emerald-700">
            {mode}
          </span>
        </div>
        <div className="grid grid-cols-1 gap-1">
          {MODE_OPTIONS.map(({ id, label, sub, icon: Icon }) => {
            const active = mode === id;
            const activeColors =
              id === "STOP"
                ? "border-rose-300 bg-rose-50 text-rose-800"
                : "border-emerald-300 bg-emerald-50 text-emerald-800";
            return (
              <button
                key={id}
                type="button"
                onClick={() => sendMode(id)}
                className={`flex items-center justify-between rounded-md border px-2.5 py-1.5 text-left transition-colors ${
                  active
                    ? activeColors
                    : "border-zinc-200 bg-zinc-50/70 text-zinc-600 hover:border-zinc-300 hover:bg-zinc-100/80 hover:text-zinc-900"
                }`}
              >
                <div className="flex items-center gap-2">
                  <Icon
                    className={`h-3.5 w-3.5 shrink-0 ${
                      active
                        ? id === "STOP"
                          ? "text-rose-600"
                          : "text-emerald-600"
                        : "text-zinc-400"
                    }`}
                  />
                  <span className="text-xs font-medium">{label}</span>
                </div>
                <span className="text-[10px] text-zinc-400">{sub}</span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Interactive WASD / Arrow Pad */}
      <div className="border-t border-zinc-100 pt-3">
        <div className="mb-2 flex items-center justify-between">
          <span className="text-xs font-semibold text-zinc-700">Manual Drive</span>
          <span className="font-mono text-[10px] text-zinc-400">WASD / Arrows</span>
        </div>

        <div className="mx-auto grid w-44 select-none grid-cols-3 gap-1.5">
          <div />
          <button
            type="button"
            onPointerDown={() => handlePadPress("forward")}
            onPointerUp={handlePadRelease}
            onPointerLeave={handlePadRelease}
            className={`flex h-10 flex-col items-center justify-center rounded-md border text-xs font-medium transition-colors ${
              isKeyHighlighted("forward")
                ? "border-emerald-400 bg-emerald-50 text-emerald-800"
                : "border-zinc-200 bg-zinc-50 text-zinc-700 hover:border-zinc-300 hover:bg-white"
            }`}
            title="Forward (W / Up)"
          >
            <ArrowUp className="h-4 w-4" />
            <span className="font-mono text-[9px] text-zinc-400">W</span>
          </button>
          <div />

          <button
            type="button"
            onPointerDown={() => handlePadPress("left")}
            onPointerUp={handlePadRelease}
            onPointerLeave={handlePadRelease}
            className={`flex h-10 flex-col items-center justify-center rounded-md border text-xs font-medium transition-colors ${
              isKeyHighlighted("left")
                ? "border-emerald-400 bg-emerald-50 text-emerald-800"
                : "border-zinc-200 bg-zinc-50 text-zinc-700 hover:border-zinc-300 hover:bg-white"
            }`}
            title="Pivot Left (A / Left)"
          >
            <ArrowLeft className="h-4 w-4" />
            <span className="font-mono text-[9px] text-zinc-400">A</span>
          </button>

          <button
            type="button"
            onClick={() => handlePadPress("stop")}
            className="flex h-10 flex-col items-center justify-center rounded-md border border-zinc-200 bg-white text-zinc-500 transition-colors hover:border-rose-300 hover:bg-rose-50 hover:text-rose-700"
            title="Stop"
          >
            <Square className="h-3.5 w-3.5" />
            <span className="font-mono text-[9px] font-medium">STOP</span>
          </button>

          <button
            type="button"
            onPointerDown={() => handlePadPress("right")}
            onPointerUp={handlePadRelease}
            onPointerLeave={handlePadRelease}
            className={`flex h-10 flex-col items-center justify-center rounded-md border text-xs font-medium transition-colors ${
              isKeyHighlighted("right")
                ? "border-emerald-400 bg-emerald-50 text-emerald-800"
                : "border-zinc-200 bg-zinc-50 text-zinc-700 hover:border-zinc-300 hover:bg-white"
            }`}
            title="Pivot Right (D / Right)"
          >
            <ArrowRight className="h-4 w-4" />
            <span className="font-mono text-[9px] text-zinc-400">D</span>
          </button>

          <div />
          <button
            type="button"
            onPointerDown={() => handlePadPress("backward")}
            onPointerUp={handlePadRelease}
            onPointerLeave={handlePadRelease}
            className={`flex h-10 flex-col items-center justify-center rounded-md border text-xs font-medium transition-colors ${
              isKeyHighlighted("backward")
                ? "border-amber-400 bg-amber-50 text-amber-800"
                : "border-zinc-200 bg-zinc-50 text-zinc-700 hover:border-zinc-300 hover:bg-white"
            }`}
            title="Reverse (S / Down)"
          >
            <ArrowDown className="h-4 w-4" />
            <span className="font-mono text-[9px] text-zinc-400">S</span>
          </button>
          <div />
        </div>
      </div>

      {/* Throttle Cap Slider */}
      <div className="border-t border-zinc-100 pt-3">
        <div className="mb-1.5 flex items-center justify-between">
          <span className="flex items-center gap-1.5 text-xs font-semibold text-zinc-700">
            <Gauge className="h-3.5 w-3.5 text-zinc-400" />
            Max Speed Cap
          </span>
          <span className="font-mono text-xs font-semibold tabular-nums text-emerald-700">
            {maxThrottle}%
          </span>
        </div>
        <input
          type="range"
          min={30}
          max={100}
          step={5}
          value={maxThrottle}
          onChange={(e) => setMaxThrottle(Number(e.target.value))}
          aria-label="Max Speed Throttle Cap"
          className="h-1.5 w-full cursor-pointer appearance-none rounded bg-zinc-200 accent-zinc-900"
        />
        <div className="mt-1 flex justify-between font-mono text-[10px] text-zinc-400">
          <span>30%</span>
          <span>65%</span>
          <span>100%</span>
        </div>
      </div>
    </section>
  );
});
