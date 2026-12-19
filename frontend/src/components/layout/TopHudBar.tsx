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
  let badgeClass = "border-rose-200 bg-rose-50 text-rose-700";
  let dotClass = "bg-rose-500";

  if (dashboardConnected && roverStatus === "CONNECTED") {
    label = "CONNECTED";
    badgeClass = "border-emerald-200 bg-emerald-50 text-emerald-700";
    dotClass = "bg-emerald-500";
  } else if (dashboardConnected && roverStatus === "RECONNECTING") {
    label = "RECONNECTING";
    badgeClass = "border-amber-200 bg-amber-50 text-amber-700";
    dotClass = "bg-amber-500 animate-ping";
  } else if (!dashboardConnected) {
    label = "OFFLINE";
  }

  return (
    <div
      className={`flex items-center gap-1.5 rounded border px-2 py-1 font-mono text-[11px] font-medium ${badgeClass}`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${dotClass}`} />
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
    <div className="hidden items-center gap-1.5 text-xs text-zinc-500 lg:flex">
      <div
        className="flex items-center gap-1.5 rounded border border-zinc-200 bg-zinc-50 px-2 py-1"
        title="Wi-Fi RSSI"
      >
        <Wifi className="h-3.5 w-3.5 text-zinc-400" />
        <span className="font-mono text-[11px] font-medium tabular-nums text-zinc-700">
          {wifiRssi !== 0 ? `${wifiRssi} dBm` : "--"}
        </span>
      </div>
      <div
        className="flex items-center gap-1.5 rounded border border-zinc-200 bg-zinc-50 px-2 py-1"
        title="Rover WebSocket RTT"
      >
        <Radio className="h-3.5 w-3.5 text-zinc-400" />
        <span className="font-mono text-[11px] font-medium tabular-nums text-zinc-700">
          {wsRttMs !== null ? `${wsRttMs.toFixed(1)} ms` : "--"}
        </span>
      </div>
      <div
        className="flex items-center gap-1.5 rounded border border-zinc-200 bg-zinc-50 px-2 py-1"
        title="Vision Inference / Video FPS"
      >
        <Cpu className="h-3.5 w-3.5 text-zinc-400" />
        <span className="font-mono text-[11px] font-medium tabular-nums text-zinc-700">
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
      className="hidden items-center gap-1.5 rounded border border-zinc-200 bg-white px-2 py-1 text-xs md:flex"
      title="Active Drive Session Timer"
    >
      <Timer className="h-3.5 w-3.5 text-zinc-400" />
      <span className="font-mono text-[11px] font-medium tabular-nums text-zinc-700">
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
      className={`flex items-center gap-2 rounded-md border px-3 py-1.5 text-xs font-semibold tracking-wide text-white transition-colors active:scale-[0.98] ${
        emergencyStop
          ? "animate-pulse border-rose-700 bg-rose-600"
          : "border-rose-700 bg-rose-600 hover:bg-rose-700"
      }`}
    >
      <OctagonAlert className="h-3.5 w-3.5" />
      <span>EMERGENCY STOP</span>
      <kbd className="hidden rounded bg-rose-800/70 px-1.5 py-0.5 font-mono text-[10px] font-medium text-rose-100 sm:inline">
        Space
      </kbd>
    </button>
  );
});

export function TopHudBar() {
  const pathname = usePathname();

  return (
    <header className="flex h-14 shrink-0 items-center justify-between gap-3 border-b border-zinc-200 bg-white px-4">
      {/* Left: Brand & Navigation Tabs */}
      <div className="flex items-center gap-4">
        <Link href="/" className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-md bg-zinc-900 text-white">
            <Sliders className="h-4 w-4" />
          </div>
          <div className="hidden sm:block">
            <div className="text-xs font-semibold tracking-tight text-zinc-900">
              AI Vision Rover
            </div>
            <div className="font-mono text-[10px] text-zinc-400">MISSION CONTROL</div>
          </div>
        </Link>

        <nav className="flex items-center gap-0.5 rounded-md border border-zinc-200 bg-zinc-100/80 p-0.5">
          {NAV_ITEMS.map(({ href, label, icon: Icon }) => {
            const active = pathname === href;
            return (
              <Link
                key={href}
                href={href}
                className={`flex items-center gap-1.5 rounded px-2.5 py-1 text-xs font-medium transition-colors ${
                  active
                    ? "bg-white text-zinc-900 shadow-sm"
                    : "text-zinc-500 hover:text-zinc-900"
                }`}
              >
                <Icon
                  className={`h-3.5 w-3.5 ${active ? "text-zinc-900" : "text-zinc-400"}`}
                />
                <span>{label}</span>
              </Link>
            );
          })}
        </nav>
      </div>

      {/* Center: Connection & Live Metrics */}
      <div className="flex items-center gap-2">
        <ConnectionPill />
        <HudMetrics />
        <SessionTimer />
      </div>

      {/* Right: Global Emergency Stop */}
      <EmergencyStopButton />
    </header>
  );
}
