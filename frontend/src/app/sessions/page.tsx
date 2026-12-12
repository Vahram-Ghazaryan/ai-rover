export default function SessionsPage() {
  return (
    <div className="flex h-full flex-col items-center justify-center gap-3 p-6 text-center">
      <div className="rounded-xl border border-slate-800 bg-slate-900/60 px-6 py-5">
        <h1 className="text-lg font-semibold text-slate-100">
          Sessions, Telemetry Replay &amp; Datasets
        </h1>
        <p className="mt-1 text-sm text-slate-400">
          Scheduled for ROV-013 — PostgreSQL session history, Recharts replay, and action
          distribution histograms.
        </p>
      </div>
    </div>
  );
}
