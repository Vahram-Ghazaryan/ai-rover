"use client";

import { TuningForm } from "@/components/settings/TuningForm";
import { ModelRegistry } from "@/components/settings/ModelRegistry";

export default function SettingsPage() {
  return (
    <div className="h-full overflow-y-auto p-4 md:p-6">
      <div className="mx-auto flex max-w-7xl flex-col gap-5">
        <div>
          <h1 className="text-lg font-bold tracking-tight text-slate-900">
            System Settings &amp; AI Models Registry
          </h1>
          <p className="text-xs text-slate-500">
            Configure live navigation thresholds, PID gains, and hot-swappable AI checkpoints.
          </p>
        </div>

        <TuningForm />
        <ModelRegistry />
      </div>
    </div>
  );
}
