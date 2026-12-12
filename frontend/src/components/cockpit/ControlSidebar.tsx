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
    <section className="flex flex-col gap-3 rounded-xl border border-slate-800/90 bg-slate-900/50 p-3 shadow-xl">
      {/* Mode Switcher */}
      <div>
        <div className="mb-2 flex items-center justify-between">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Navigation Mode
          </span>
          <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-emerald-300">
            {mode}
          </span>
        </div>
        <div className="grid grid-cols-1 gap-1.5">
          {MODE_OPTIONS.map(({ id, label, sub, icon: Icon }) => {
            const active = mode === id;
            const activeColors =
              id === "STOP"
                ? "border-rose-500/50 bg-rose-500/15 text-rose-200"
                : "border-emerald-500/50 bg-emerald-500/15 text-emerald-200";
            return (
              <button
                key={id}
                type="button"
                onClick={() => sendMode(id)}
                className={`flex items-center justify-between rounded-lg border px-2.5 py-1.5 text-left transition-all ${
                  active
                    ? activeColors
                    : "border-slate-800 bg-slate-950/60 text-slate-400 hover:border-slate-700 hover:text-slate-200"
                }`}
              >
                <div className="flex items-center gap-2">
                  <Icon className="h-3.5 w-3.5 shrink-0" />
                  <span className="text-xs font-semibold">{label}</span>
                </div>
                <span className="text-[10px] opacity-75">{sub}</span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Interactive WASD / Arrow Pad */}
      <div className="border-t border-slate-800/80 pt-2.5">
        <div className="mb-2 flex items-center justify-between">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Manual Drive Pad
          </span>
          <span className="text-[10px] text-slate-500">WASD / Arrows</span>
        </div>

        <div className="mx-auto grid w-44 grid-cols-3 gap-1.5 select-none">
          <div />
          <button
            type="button"
            onPointerDown={() => handlePadPress("forward")}
            onPointerUp={handlePadRelease}
            onPointerLeave={handlePadRelease}
            className={`flex h-11 flex-col items-center justify-center rounded-lg border text-xs font-bold transition-all ${
              isKeyHighlighted("forward")
                ? "border-emerald-400 bg-emerald-500/25 text-emerald-200 shadow-inner"
                : "border-slate-700/80 bg-slate-950/80 text-slate-300 hover:border-slate-600"
            }`}
            title="Forward (W / Up)"
          >
            <ArrowUp className="h-4 w-4" />
            <span className="text-[9px] text-slate-400">W</span>
          </button>
          <div />

          <button
            type="button"
            onPointerDown={() => handlePadPress("left")}
            onPointerUp={handlePadRelease}
            onPointerLeave={handlePadRelease}
            className={`flex h-11 flex-col items-center justify-center rounded-lg border text-xs font-bold transition-all ${
              isKeyHighlighted("left")
                ? "border-emerald-400 bg-emerald-500/25 text-emerald-200 shadow-inner"
                : "border-slate-700/80 bg-slate-950/80 text-slate-300 hover:border-slate-600"
            }`}
            title="Pivot Left (A / Left)"
          >
            <ArrowLeft className="h-4 w-4" />
            <span className="text-[9px] text-slate-400">A</span>
          </button>

          <button
            type="button"
            onClick={() => handlePadPress("stop")}
            className="flex h-11 flex-col items-center justify-center rounded-lg border border-slate-700/80 bg-slate-900 text-slate-400 transition-colors hover:border-rose-500/50 hover:text-rose-300"
            title="Stop"
          >
            <Square className="h-3.5 w-3.5" />
            <span className="text-[9px]">STOP</span>
          </button>

          <button
            type="button"
            onPointerDown={() => handlePadPress("right")}
            onPointerUp={handlePadRelease}
            onPointerLeave={handlePadRelease}
            className={`flex h-11 flex-col items-center justify-center rounded-lg border text-xs font-bold transition-all ${
              isKeyHighlighted("right")
                ? "border-emerald-400 bg-emerald-500/25 text-emerald-200 shadow-inner"
                : "border-slate-700/80 bg-slate-950/80 text-slate-300 hover:border-slate-600"
            }`}
            title="Pivot Right (D / Right)"
          >
            <ArrowRight className="h-4 w-4" />
            <span className="text-[9px] text-slate-400">D</span>
          </button>

          <div />
          <button
            type="button"
            onPointerDown={() => handlePadPress("backward")}
            onPointerUp={handlePadRelease}
            onPointerLeave={handlePadRelease}
            className={`flex h-11 flex-col items-center justify-center rounded-lg border text-xs font-bold transition-all ${
              isKeyHighlighted("backward")
                ? "border-amber-400 bg-amber-500/25 text-amber-200 shadow-inner"
                : "border-slate-700/80 bg-slate-950/80 text-slate-300 hover:border-slate-600"
            }`}
            title="Reverse (S / Down)"
          >
            <ArrowDown className="h-4 w-4" />
            <span className="text-[9px] text-slate-400">S</span>
          </button>
          <div />
        </div>
      </div>

      {/* Throttle Cap Slider */}
      <div className="border-t border-slate-800/80 pt-2.5">
        <div className="mb-1.5 flex items-center justify-between">
          <span className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            <Gauge className="h-3.5 w-3.5" />
            Max Speed Cap
          </span>
          <span className="font-mono text-xs font-bold text-emerald-300">{maxThrottle}%</span>
        </div>
        <input
          type="range"
          min={30}
          max={100}
          step={5}
          value={maxThrottle}
          onChange={(e) => setMaxThrottle(Number(e.target.value))}
          aria-label="Max Speed Throttle Cap"
          className="h-1.5 w-full cursor-pointer appearance-none rounded-lg bg-slate-800 accent-emerald-400"
        />
        <div className="mt-1 flex justify-between font-mono text-[10px] text-slate-500">
          <span>30%</span>
          <span>65%</span>
          <span>100%</span>
        </div>
      </div>
    </section>
  );
});
