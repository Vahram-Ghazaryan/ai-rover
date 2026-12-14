"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { CheckCircle2, Cpu, Plus, Sparkles, X } from "lucide-react";
import {
  activateModel,
  AIModelItem,
  fetchModels,
  ModelPhase,
  registerModel,
} from "@/lib/api";

const PHASES: ModelPhase[] = ["YOLO", "CNN_BC", "RL_PPO", "RL_DQN"];

const PHASE_LABELS: Record<ModelPhase, string> = {
  YOLO: "Phase 1 — YOLOv8 Perception",
  CNN_BC: "Phase 2 — Behavioral Cloning CNN",
  RL_PPO: "Phase 3 — PPO Reinforcement Learning",
  RL_DQN: "Phase 3 — DQN Reinforcement Learning",
};

function formatMetrics(metrics: Record<string, unknown>): string {
  const entries = Object.entries(metrics || {});
  if (entries.length === 0) return "No evaluation metrics";
  return entries
    .map(([k, v]) => {
      if (typeof v === "number") return `${k}: ${Number.isInteger(v) ? v : v.toFixed(3)}`;
      return `${k}: ${String(v)}`;
    })
    .join(" · ");
}

export function ModelRegistry() {
  const [models, setModels] = useState<AIModelItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [activatingId, setActivatingId] = useState<string | null>(null);
  const [showForm, setShowForm] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [toastMsg, setToastMsg] = useState<string | null>(null);

  // Registration form state
  const [name, setName] = useState("");
  const [phase, setPhase] = useState<ModelPhase>("YOLO");
  const [version, setVersion] = useState("1.0");
  const [weightsPath, setWeightsPath] = useState("../ml/weights/");
  const [metricKey, setMetricKey] = useState("mAP50");
  const [metricVal, setMetricVal] = useState("0.55");
  const [submitting, setSubmitting] = useState(false);

  const loadModels = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const items = await fetchModels();
      setModels(items);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load AI models");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadModels();
  }, [loadModels]);

  const showToast = (msg: string) => {
    setToastMsg(msg);
    setTimeout(() => {
      setToastMsg((curr) => (curr === msg ? null : curr));
    }, 3500);
  };

  const grouped = useMemo(() => {
    const map: Record<ModelPhase, AIModelItem[]> = {
      YOLO: [],
      CNN_BC: [],
      RL_PPO: [],
      RL_DQN: [],
    };
    for (const m of models) {
      if (m.phase in map) {
        map[m.phase].push(m);
      }
    }
    return map;
  }, [models]);

  const handleActivate = async (model: AIModelItem) => {
    setActivatingId(model.id);
    setErrorMsg(null);
    try {
      const updated = await activateModel(model.id);
      await loadModels();
      showToast(
        updated.hot_swapped
          ? `Activated & hot-swapped ${model.name}`
          : `Activated ${model.name}`,
      );
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to activate model");
    } finally {
      setActivatingId(null);
    }
  };

  const handleRegister = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !weightsPath.trim()) {
      setErrorMsg("Model name and weights path are required.");
      return;
    }
    setSubmitting(true);
    setErrorMsg(null);
    try {
      const parsedMetric = Number(metricVal);
      const metrics =
        metricKey.trim() && !Number.isNaN(parsedMetric)
          ? { [metricKey.trim()]: parsedMetric }
          : {};
      await registerModel({
        name: name.trim(),
        phase,
        version: version.trim() || "1.0",
        weights_path: weightsPath.trim(),
        metrics,
      });
      setShowForm(false);
      setName("");
      setWeightsPath("../ml/weights/");
      await loadModels();
      showToast("Model checkpoint registered.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to register model");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="flex flex-col gap-4 rounded-xl border border-slate-800/90 bg-slate-900/60 p-5">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 pb-3">
        <div className="flex items-center gap-2">
          <Cpu className="h-4 w-4 text-sky-400" />
          <div>
            <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-100">
              AI Model Registry &amp; Hot-Swap
            </h2>
            <p className="text-xs text-slate-400">
              Register weights from <code className="text-slate-300">ml/weights/</code> and
              hot-swap active checkpoints without downtime.
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {toastMsg && (
            <div className="flex items-center gap-1.5 rounded-full border border-emerald-500/40 bg-emerald-500/15 px-3 py-1 text-xs font-medium text-emerald-300">
              <CheckCircle2 className="h-3.5 w-3.5" />
              <span>{toastMsg}</span>
            </div>
          )}
          <button
            type="button"
            onClick={() => setShowForm((v) => !v)}
            className="flex items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/15 px-3 py-1.5 text-xs font-semibold text-sky-200 hover:bg-sky-500/25"
          >
            {showForm ? <X className="h-3.5 w-3.5" /> : <Plus className="h-3.5 w-3.5" />}
            <span>{showForm ? "Cancel" : "Register Weights"}</span>
          </button>
        </div>
      </div>

      {errorMsg && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
          {errorMsg}
        </div>
      )}

      {showForm && (
        <form
          onSubmit={handleRegister}
          className="grid grid-cols-1 gap-3 rounded-lg border border-slate-700/80 bg-slate-950/70 p-4 sm:grid-cols-2 lg:grid-cols-6"
        >
          <label className="flex flex-col gap-1 lg:col-span-2">
            <span className="text-[11px] text-slate-400">Model Name</span>
            <input
              type="text"
              placeholder="e.g. YOLOv8s Indoor"
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="rounded border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100 focus:border-sky-500 focus:outline-none"
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[11px] text-slate-400">Phase</span>
            <select
              value={phase}
              onChange={(e) => setPhase(e.target.value as ModelPhase)}
              className="rounded border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100 focus:border-sky-500 focus:outline-none"
            >
              {PHASES.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[11px] text-slate-400">Version</span>
            <input
              type="text"
              value={version}
              onChange={(e) => setVersion(e.target.value)}
              className="rounded border border-slate-700 bg-slate-900 px-2.5 py-1.5 font-mono text-xs text-slate-100 focus:border-sky-500 focus:outline-none"
            />
          </label>
          <label className="flex flex-col gap-1 lg:col-span-2">
            <span className="text-[11px] text-slate-400">Weights Path</span>
            <input
              type="text"
              placeholder="../ml/weights/yolov8s.pt"
              value={weightsPath}
              onChange={(e) => setWeightsPath(e.target.value)}
              className="rounded border border-slate-700 bg-slate-900 px-2.5 py-1.5 font-mono text-xs text-slate-100 focus:border-sky-500 focus:outline-none"
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[11px] text-slate-400">Metric Name</span>
            <input
              type="text"
              placeholder="mAP50 / val_acc"
              value={metricKey}
              onChange={(e) => setMetricKey(e.target.value)}
              className="rounded border border-slate-700 bg-slate-900 px-2.5 py-1.5 font-mono text-xs text-slate-100 focus:border-sky-500 focus:outline-none"
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[11px] text-slate-400">Metric Value</span>
            <input
              type="number"
              step="0.001"
              value={metricVal}
              onChange={(e) => setMetricVal(e.target.value)}
              className="rounded border border-slate-700 bg-slate-900 px-2.5 py-1.5 font-mono text-xs text-slate-100 focus:border-sky-500 focus:outline-none"
            />
          </label>
          <div className="flex items-end sm:col-span-2 lg:col-span-4 lg:justify-end">
            <button
              type="submit"
              disabled={submitting}
              className="rounded-lg border border-emerald-500/40 bg-emerald-500/20 px-4 py-1.5 text-xs font-semibold text-emerald-200 hover:bg-emerald-500/30 disabled:opacity-50"
            >
              {submitting ? "Registering..." : "Create Registry Entry"}
            </button>
          </div>
        </form>
      )}

      {loading ? (
        <div className="py-8 text-center text-xs text-slate-500">Loading model registry...</div>
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          {PHASES.map((p) => {
            const list = grouped[p];
            return (
              <div
                key={p}
                className="flex flex-col gap-2 rounded-lg border border-slate-800 bg-slate-950/50 p-3.5"
              >
                <div className="flex items-center justify-between border-b border-slate-800/80 pb-2">
                  <span className="text-xs font-semibold text-slate-200">
                    {PHASE_LABELS[p]}
                  </span>
                  <span className="font-mono text-[11px] text-slate-500">
                    {list.length} checkpoint{list.length === 1 ? "" : "s"}
                  </span>
                </div>

                {list.length === 0 ? (
                  <p className="py-3 text-xs text-slate-500">
                    No checkpoints registered for {p}.
                  </p>
                ) : (
                  <div className="flex flex-col gap-2">
                    {list.map((m) => (
                      <div
                        key={m.id}
                        className={`flex items-center justify-between gap-3 rounded-lg border px-3 py-2.5 ${
                          m.is_active
                            ? "border-emerald-500/40 bg-emerald-500/10"
                            : "border-slate-800 bg-slate-900/70"
                        }`}
                      >
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-2">
                            <span className="truncate text-xs font-semibold text-slate-100">
                              {m.name}
                            </span>
                            <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
                              v{m.version}
                            </span>
                            {m.is_active && (
                              <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/40 bg-emerald-500/20 px-2 py-0.5 text-[10px] font-semibold text-emerald-300">
                                <Sparkles className="h-2.5 w-2.5" />
                                ACTIVE
                              </span>
                            )}
                          </div>
                          <div className="mt-1 truncate font-mono text-[11px] text-slate-400">
                            {m.weights_path}
                          </div>
                          <div className="mt-0.5 text-[11px] text-slate-400">
                            {formatMetrics(m.metrics)}
                          </div>
                        </div>

                        {!m.is_active && (
                          <button
                            type="button"
                            disabled={activatingId === m.id}
                            onClick={() => void handleActivate(m)}
                            className="shrink-0 rounded-lg border border-sky-500/40 bg-sky-500/15 px-3 py-1.5 text-xs font-semibold text-sky-200 hover:bg-sky-500/25 disabled:opacity-50"
                          >
                            {activatingId === m.id ? "Activating..." : "Activate"}
                          </button>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
