"use client";

import { useEffect } from "react";
import { useDashboardSocket } from "@/hooks/useDashboardSocket";
import { useRoverStore } from "@/store/useRoverStore";
import { TopHudBar } from "./TopHudBar";

function isEditableElement(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  const tag = target.tagName;
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") {
    return true;
  }
  return target.isContentEditable;
}

export function MissionControlShell({ children }: { children: React.ReactNode }) {
  useDashboardSocket();

  useEffect(() => {
    const handleGlobalSpacebar = (event: KeyboardEvent) => {
      if (event.code !== "Space" && event.key !== " ") return;
      if (isEditableElement(event.target)) return;

      event.preventDefault();
      event.stopPropagation();
      useRoverStore.getState().triggerEmergencyStop();
    };

    window.addEventListener("keydown", handleGlobalSpacebar, { capture: true });
    return () => {
      window.removeEventListener("keydown", handleGlobalSpacebar, { capture: true });
    };
  }, []);

  return (
    <div className="flex h-screen w-screen flex-col overflow-hidden bg-slate-950 text-slate-100">
      <TopHudBar />
      <main className="min-h-0 flex-1 overflow-hidden">{children}</main>
    </div>
  );
}
