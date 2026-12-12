"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { memo, useEffect, useState } from "react";
import {
  Activity,
  Cpu,
  Database,
  OctagonAlert,
  Radio,
  Settings,
  Sliders,
  Timer,
  Wifi,
} from "lucide-react";
import { useRoverStore } from "@/store/useRoverStore";

const NAV_ITEMS = [
  { href: "/", label: "Live Cockpit", icon: Activity },
  { href: "/sessions", label: "Sessions", icon: Database },
  { href: "/settings", label: "Settings", icon: Settings },
] as const;

const ConnectionPill = memo(function ConnectionPill() {
  const dashboardConnected = useRoverStore((s) => s.connection.dashboardConnected);
  const roverStatus = useRoverStore((s) => s.connection.roverStatus);

  let label = "DISCONNECTED";
  let badgeClass = "border-rose-500/40 bg-rose-500/15 text-rose-300";
  let dotClass = "bg-rose-400";

  if (dashboardConnected && roverStatus === "CONNECTED") {
    label = "CONNECTED";
    badgeClass = "border-emerald-500/40 bg-emerald-500/15 text-emerald-300";
    dotClass = "bg-emerald-400 animate-pulse";
  } else if (dashboardConnected && roverStatus === "RECONNECTING") {
    label = "RECONNECTING";
    badgeClass = "border-amber-500/40 bg-amber-500/15 text-amber-300";
    dotClass = "bg-amber-400 animate-ping";
  } else if (!dashboardConnected) {
    label = "BACKEND OFFLINE";
  }

  return (
    <div
      className={`flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-semibold tracking-wider ${badgeClass}`}
    >
      <span className={`h-2 w-2 rounded-full ${dotClass}`} />
      <span>{label}</span>
    </div>
  );
});

const HudMetrics = memo(function HudMetrics() {
  const wifiRssi = useRoverStore((s) => s.connection.wifiRssi);
  const wsRttMs = useRoverStore((s) => s.connection.wsRttMs);
  const inferenceFps = useRoverStore((s) => s.vision.inferenceFps);
  const streamFps = useRoverStore((s) => s.vision.streamFps);

  return (
    <div className="hidden items-center gap-4 text-xs text-slate-400 lg:flex">
      <div className="flex items-center gap-1.5" title="Wi-Fi RSSI">
        <Wifi className="h-3.5 w-3.5 text-slate-500" />
        <span className="font-mono text-slate-200">{wifiRssi !== 0 ? `${wifiRssi} dBm` : "--"}</span>
      </div>
      <div className="flex items-center gap-1.5" title="Rover WebSocket RTT">
        <Radio className="h-3.5 w-3.5 text-slate-500" />
        <span className="font-mono text-slate-200">
          {wsRttMs !== null ? `${wsRttMs.toFixed(1)} ms` : "--"}
        </span>
      </div>
      <div className="flex items-center gap-1.5" title="Vision Inference / Video FPS">
        <Cpu className="h-3.5 w-3.5 text-slate-500" />
        <span className="font-mono text-slate-200">
          {inferenceFps > 0 ? `${inferenceFps.toFixed(1)} YOLO` : `${streamFps.toFixed(1)} VID`} FPS
        </span>
      </div>
    </div>
  );
});

const SessionTimer = memo(function SessionTimer() {
  const sessionStartedAt = useRoverStore((s) => s.control.sessionStartedAt);
  const mode = useRoverStore((s) => s.control.mode);
  const [elapsedSec, setElapsedSec] = useState(0);

  useEffect(() => {
    if (!sessionStartedAt || mode === "STOP") {
      setElapsedSec(0);
      return;
    }
    const update = () => {
      setElapsedSec(Math.max(0, Math.floor((Date.now() - sessionStartedAt) / 1000)));
    };
    update();
    const id = setInterval(update, 1000);
    return () => clearInterval(id);
  }, [sessionStartedAt, mode]);

  const mins = String(Math.floor(elapsedSec / 60)).padStart(2, "0");
  const secs = String(elapsedSec % 60).padStart(2, "0");

  return (
    <div
      className="hidden items-center gap-1.5 rounded-md border border-slate-800 bg-slate-900/80 px-2.5 py-1 text-xs md:flex"
      title="Active Drive Session Timer"
    >
      <Timer className="h-3.5 w-3.5 text-slate-400" />
      <span className="font-mono text-slate-200">
        {mins}:{secs}
      </span>
    </div>
  );
});

const EmergencyStopButton = memo(function EmergencyStopButton() {
  const triggerEmergencyStop = useRoverStore((s) => s.triggerEmergencyStop);
  const emergencyStop = useRoverStore((s) => s.telemetry.emergencyStop);

  return (
    <button
      type="button"
      onClick={triggerEmergencyStop}
      data-testid="emergency-stop-btn"
      className={`flex items-center gap-2 rounded-lg border px-3.5 py-1.5 text-xs font-bold uppercase tracking-wider shadow-lg transition-all active:scale-95 ${
        emergencyStop
          ? "animate-pulse border-rose-400 bg-rose-600 text-white shadow-rose-600/40"
          : "border-rose-500/70 bg-rose-600/90 text-white shadow-rose-900/40 hover:bg-rose-500"
      }`}
    >
      <OctagonAlert className="h-4 w-4" />
      <span>EMERGENCY STOP</span>
      <kbd className="hidden rounded bg-rose-950/80 px-1.5 py-0.5 font-mono text-[10px] text-rose-200 sm:inline">
        Space
      </kbd>
    </button>
  );
});

export function TopHudBar() {
  const pathname = usePathname();

  return (
    <header className="flex h-14 shrink-0 items-center justify-between border-b border-slate-800/90 bg-slate-950/95 px-4 backdrop-blur">
      {/* Left: Brand & Navigation Tabs */}
      <div className="flex items-center gap-4">
        <div className="flex items-center gap-2">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-emerald-500/30 bg-emerald-500/10 text-emerald-400">
            <Sliders className="h-4 w-4" />
          </div>
          <div className="hidden sm:block">
            <div className="text-xs font-bold uppercase tracking-widest text-slate-100">
              Ai Rover
            </div>
            <div className="text-[10px] font-medium text-slate-500">MISSION CONTROL</div>
          </div>
        </div>

        <nav className="flex items-center gap-1 rounded-lg border border-slate-800/80 bg-slate-900/70 p-0.5">
          {NAV_ITEMS.map(({ href, label, icon: Icon }) => {
            const active = pathname === href;
            return (
              <Link
                key={href}
                href={href}
                className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                  active
                    ? "bg-slate-800 text-emerald-300 shadow-sm"
                    : "text-slate-400 hover:bg-slate-800/50 hover:text-slate-200"
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                <span>{label}</span>
              </Link>
            );
          })}
        </nav>
      </div>

      {/* Center: Connection & Live Metrics */}
      <div className="flex items-center gap-4">
        <ConnectionPill />
        <HudMetrics />
        <SessionTimer />
      </div>

      {/* Right: Global Emergency Stop */}
      <EmergencyStopButton />
    </header>
  );
}
