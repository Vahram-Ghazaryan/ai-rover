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

  const fieldInput =
    "rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-900 focus:border-sky-400 focus:outline-none";

  return (
    <div className="card-surface flex flex-col gap-4 p-5">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3.5">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-xl border border-sky-200 bg-sky-50 text-sky-600">
            <Cpu className="h-4 w-4" />
          </div>
          <div>
            <h2 className="text-xs font-bold uppercase tracking-wider text-slate-800">
              AI Model Registry &amp; Hot-Swap
            </h2>
            <p className="text-xs text-slate-500">
              Register weights from{" "}
              <code className="rounded bg-slate-100 px-1 py-0.5 text-slate-700">ml/weights/</code>{" "}
              and hot-swap active checkpoints without downtime.
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {toastMsg && (
            <div className="flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 text-xs font-semibold text-emerald-700">
              <CheckCircle2 className="h-3.5 w-3.5" />
              <span>{toastMsg}</span>
            </div>
          )}
          <button
            type="button"
            onClick={() => setShowForm((v) => !v)}
            className="flex items-center gap-1.5 rounded-xl border border-sky-200 bg-sky-50 px-3.5 py-2 text-xs font-semibold text-sky-700 transition-colors hover:bg-sky-100"
          >
            {showForm ? <X className="h-3.5 w-3.5" /> : <Plus className="h-3.5 w-3.5" />}
            <span>{showForm ? "Cancel" : "Register Weights"}</span>
          </button>
        </div>
      </div>

      {errorMsg && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2 text-xs font-medium text-rose-700">
          {errorMsg}
        </div>
      )}

      {showForm && (
        <form
          onSubmit={handleRegister}
          className="grid grid-cols-1 gap-3 rounded-xl border border-slate-200/80 bg-slate-50/70 p-4 sm:grid-cols-2 lg:grid-cols-6"
        >
          <label className="flex flex-col gap-1 lg:col-span-2">
            <span className="text-[11px] font-semibold text-slate-600">Model Name</span>
            <input
              type="text"
              placeholder="e.g. YOLOv8s Indoor"
              value={name}
              onChange={(e) => setName(e.target.value)}
              className={fieldInput}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[11px] font-semibold text-slate-600">Phase</span>
            <select
              value={phase}
              onChange={(e) => setPhase(e.target.value as ModelPhase)}
              className={fieldInput}
            >
              {PHASES.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[11px] font-semibold text-slate-600">Version</span>
            <input
              type="text"
              value={version}
              onChange={(e) => setVersion(e.target.value)}
              className={`${fieldInput} font-mono`}
            />
          </label>
          <label className="flex flex-col gap-1 lg:col-span-2">
            <span className="text-[11px] font-semibold text-slate-600">Weights Path</span>
            <input
              type="text"
              placeholder="../ml/weights/yolov8s.pt"
              value={weightsPath}
              onChange={(e) => setWeightsPath(e.target.value)}
              className={`${fieldInput} font-mono`}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[11px] font-semibold text-slate-600">Metric Name</span>
            <input
              type="text"
              placeholder="mAP50 / val_acc"
              value={metricKey}
              onChange={(e) => setMetricKey(e.target.value)}
              className={`${fieldInput} font-mono`}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[11px] font-semibold text-slate-600">Metric Value</span>
            <input
              type="number"
              step="0.001"
              value={metricVal}
              onChange={(e) => setMetricVal(e.target.value)}
              className={`${fieldInput} font-mono`}
            />
          </label>
          <div className="flex items-end sm:col-span-2 lg:col-span-4 lg:justify-end">
            <button
              type="submit"
              disabled={submitting}
              className="rounded-xl border border-emerald-600 bg-emerald-600 px-4 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-emerald-700 disabled:opacity-50"
            >
              {submitting ? "Registering..." : "Create Registry Entry"}
            </button>
          </div>
        </form>
      )}

      {loading ? (
        <div className="py-8 text-center text-xs text-slate-400">Loading model registry...</div>
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          {PHASES.map((p) => {
            const list = grouped[p];
            return (
              <div
                key={p}
                className="flex flex-col gap-2.5 rounded-xl border border-slate-200/80 bg-slate-50/50 p-4"
              >
                <div className="flex items-center justify-between border-b border-slate-200/70 pb-2">
                  <span className="text-xs font-bold text-slate-800">{PHASE_LABELS[p]}</span>
                  <span className="font-mono text-[11px] text-slate-400">
                    {list.length} checkpoint{list.length === 1 ? "" : "s"}
                  </span>
                </div>

                {list.length === 0 ? (
                  <p className="py-3 text-xs text-slate-400">
                    No checkpoints registered for {p}.
                  </p>
                ) : (
                  <div className="flex flex-col gap-2">
                    {list.map((m) => (
                      <div
                        key={m.id}
                        className={`flex items-center justify-between gap-3 rounded-xl border px-3.5 py-2.5 transition-colors ${
                          m.is_active
                            ? "border-emerald-200 bg-emerald-50/80 shadow-sm"
                            : "border-slate-200/80 bg-white hover:border-slate-300"
                        }`}
                      >
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center gap-2">
                            <span className="truncate text-xs font-bold text-slate-900">
                              {m.name}
                            </span>
                            <span className="rounded-md border border-slate-200 bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] font-medium text-slate-600">
                              v{m.version}
                            </span>
                            {m.is_active && (
                              <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-100/80 px-2 py-0.5 text-[10px] font-bold text-emerald-700">
                                <Sparkles className="h-2.5 w-2.5" />
                                ACTIVE
                              </span>
                            )}
                          </div>
                          <div className="mt-1 truncate font-mono text-[11px] text-slate-500">
                            {m.weights_path}
                          </div>
                          <div className="mt-0.5 text-[11px] text-slate-500">
                            {formatMetrics(m.metrics)}
                          </div>
                        </div>

                        {!m.is_active && (
                          <button
                            type="button"
                            disabled={activatingId === m.id}
                            onClick={() => void handleActivate(m)}
                            className="shrink-0 rounded-xl border border-sky-200 bg-sky-50 px-3 py-1.5 text-xs font-semibold text-sky-700 hover:bg-sky-100 disabled:opacity-50"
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
