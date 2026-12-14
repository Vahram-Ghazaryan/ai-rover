"use client";

import { ControlSidebar } from "@/components/cockpit/ControlSidebar";
import { MiniMapOverlay } from "@/components/cockpit/MiniMapOverlay";
import { RecorderCard } from "@/components/cockpit/RecorderCard";
import { TelemetryStrip } from "@/components/cockpit/TelemetryStrip";
import { VideoViewport } from "@/components/cockpit/VideoViewport";
import { useKeyboardDrive } from "@/hooks/useKeyboardDrive";

export default function LiveCockpitPage() {
  useKeyboardDrive();

  return (
    <div className="flex h-full flex-col overflow-hidden">
      {/* Main Cockpit Row: Video Viewport + Right Control Sidebar */}
      <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-hidden p-3 lg:flex-row">
        <VideoViewport />

        <aside className="flex w-full shrink-0 flex-col gap-3 overflow-y-auto lg:w-80 xl:w-[340px]">
          <ControlSidebar />
          <MiniMapOverlay />
          <RecorderCard />
        </aside>
      </div>

      {/* Bottom Telemetry Strip */}
      <TelemetryStrip />
    </div>
  );
}
