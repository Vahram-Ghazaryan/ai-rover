"use client";

import { useEffect, useState } from "react";
import { CheckCircle2, RotateCcw, Save, Sliders } from "lucide-react";
import { fetchSettings, patchSettings, SystemSettingsValues } from "@/lib/api";

const DEFAULT_VALUES: SystemSettingsValues = {
  safe_stop_cm: 20.0,
  caution_cm: 40.0,
  default_cruise_speed: 60,
  yolo_conf: 0.45,
  pid_kp: 1.2,
  pid_ki: 0.4,
};

export function TuningForm() {
  const [values, setValues] = useState<SystemSettingsValues>(DEFAULT_VALUES);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [toastMsg, setToastMsg] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    fetchSettings()
      .then((res) => {
        if (!cancelled) {
          setValues({
            safe_stop_cm: Number(res.values.safe_stop_cm ?? DEFAULT_VALUES.safe_stop_cm),
            caution_cm: Number(res.values.caution_cm ?? DEFAULT_VALUES.caution_cm),
            default_cruise_speed: Number(
              res.values.default_cruise_speed ?? DEFAULT_VALUES.default_cruise_speed,
            ),
            yolo_conf: Number(res.values.yolo_conf ?? DEFAULT_VALUES.yolo_conf),
            pid_kp: Number(res.values.pid_kp ?? DEFAULT_VALUES.pid_kp),
            pid_ki: Number(res.values.pid_ki ?? DEFAULT_VALUES.pid_ki),
          });
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setErrorMsg(err instanceof Error ? err.message : "Failed to load settings");
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const showToast = (msg: string) => {
    setToastMsg(msg);
    setTimeout(() => {
      setToastMsg((curr) => (curr === msg ? null : curr));
    }, 3500);
  };

  const validate = (v: SystemSettingsValues): string | null => {
    if (v.safe_stop_cm < 5 || v.safe_stop_cm > 100) {
      return "Safe Stop Distance must be between 5 and 100 cm.";
    }
    if (v.caution_cm <= v.safe_stop_cm || v.caution_cm > 250) {
      return "Caution Distance must be greater than Safe Stop Distance and <= 250 cm.";
    }
    if (v.default_cruise_speed < 40 || v.default_cruise_speed > 100) {
      return "Default Cruise Speed must be between 40% and 100%.";
    }
    if (v.yolo_conf < 0.1 || v.yolo_conf > 0.95) {
      return "YOLOv8 Confidence must be between 0.10 and 0.95.";
    }
    if (v.pid_kp < 0 || v.pid_ki < 0) {
      return "PID gains (Kp, Ki) must be non-negative.";
    }
    return null;
  };

  const handleSave = async (target: SystemSettingsValues, label = "Settings saved and applied live.") => {
    const validationError = validate(target);
    if (validationError) {
      setErrorMsg(validationError);
      return;
    }
    setErrorMsg(null);
    setSaving(true);
    try {
      const res = await patchSettings(target);
      setValues({
        safe_stop_cm: Number(res.values.safe_stop_cm),
        caution_cm: Number(res.values.caution_cm),
        default_cruise_speed: Number(res.values.default_cruise_speed),
        yolo_conf: Number(res.values.yolo_conf),
        pid_kp: Number(res.values.pid_kp),
        pid_ki: Number(res.values.pid_ki),
      });
      showToast(label);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to save settings");
    } finally {
      setSaving(false);
    }
  };

  const onSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    void handleSave(values);
  };

  const handleReset = () => {
    setValues(DEFAULT_VALUES);
    void handleSave(DEFAULT_VALUES, "Reset to default parameters and pushed live.");
  };

  const updateField = (key: keyof SystemSettingsValues, raw: string) => {
    const num = Number(raw);
    if (Number.isNaN(num)) return;
    setValues((prev) => ({ ...prev, [key]: num }));
  };

  return (
    <form
      onSubmit={onSubmit}
      className="flex flex-col gap-4 rounded-xl border border-slate-800/90 bg-slate-900/60 p-5"
    >
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 pb-3">
        <div className="flex items-center gap-2">
          <Sliders className="h-4 w-4 text-emerald-400" />
          <div>
            <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-100">
              Live Navigation &amp; PID Tuning
            </h2>
            <p className="text-xs text-slate-400">
              Persisted to PostgreSQL and hot-reloaded into RuleBasedYoloPolicy, VisionWorker &amp; Rover PI.
            </p>
          </div>
        </div>

        {toastMsg && (
          <div className="flex items-center gap-1.5 rounded-full border border-emerald-500/40 bg-emerald-500/15 px-3 py-1 text-xs font-medium text-emerald-300">
            <CheckCircle2 className="h-3.5 w-3.5" />
            <span>{toastMsg}</span>
          </div>
        )}
      </div>

      {errorMsg && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
          {errorMsg}
        </div>
      )}

      {loading ? (
        <div className="py-8 text-center text-xs text-slate-500">Loading runtime settings...</div>
      ) : (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          <label className="flex flex-col gap-1.5">
            <span className="text-xs font-medium text-slate-300">Safe Stop Distance (cm)</span>
            <input
              type="number"
              step="0.5"
              min={5}
              max={100}
              value={values.safe_stop_cm}
              onChange={(e) => updateField("safe_stop_cm", e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-sm text-slate-100 focus:border-emerald-500 focus:outline-none"
            />
            <span className="text-[11px] text-slate-500">Rule 1 ultrasonic reflex threshold</span>
          </label>

          <label className="flex flex-col gap-1.5">
            <span className="text-xs font-medium text-slate-300">Caution Distance (cm)</span>
            <input
              type="number"
              step="0.5"
              min={10}
              max={250}
              value={values.caution_cm}
              onChange={(e) => updateField("caution_cm", e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-sm text-slate-100 focus:border-emerald-500 focus:outline-none"
            />
            <span className="text-[11px] text-slate-500">Rule 2 pivot zone threshold</span>
          </label>

          <label className="flex flex-col gap-1.5">
            <span className="text-xs font-medium text-slate-300">Default Cruise Speed (%)</span>
            <input
              type="number"
              step="1"
              min={40}
              max={100}
              value={values.default_cruise_speed}
              onChange={(e) => updateField("default_cruise_speed", e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-sm text-slate-100 focus:border-emerald-500 focus:outline-none"
            />
            <span className="text-[11px] text-slate-500">Rule 4 clear corridor speed (40–100%)</span>
          </label>

          <label className="flex flex-col gap-1.5">
            <span className="text-xs font-medium text-slate-300">YOLOv8 Confidence</span>
            <input
              type="number"
              step="0.05"
              min={0.1}
              max={0.95}
              value={values.yolo_conf}
              onChange={(e) => updateField("yolo_conf", e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-sm text-slate-100 focus:border-emerald-500 focus:outline-none"
            />
            <span className="text-[11px] text-slate-500">Detection &amp; fusion threshold (0.10–0.95)</span>
          </label>

          <label className="flex flex-col gap-1.5">
            <span className="text-xs font-medium text-slate-300">Straight-Line PI: Kp</span>
            <input
              type="number"
              step="0.1"
              min={0}
              max={10}
              value={values.pid_kp}
              onChange={(e) => updateField("pid_kp", e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-sm text-slate-100 focus:border-emerald-500 focus:outline-none"
            />
            <span className="text-[11px] text-slate-500">Proportional wheel sync gain</span>
          </label>

          <label className="flex flex-col gap-1.5">
            <span className="text-xs font-medium text-slate-300">Straight-Line PI: Ki</span>
            <input
              type="number"
              step="0.05"
              min={0}
              max={10}
              value={values.pid_ki}
              onChange={(e) => updateField("pid_ki", e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-sm text-slate-100 focus:border-emerald-500 focus:outline-none"
            />
            <span className="text-[11px] text-slate-500">Integral wheel sync gain</span>
          </label>
        </div>
      )}

      <div className="flex flex-wrap items-center justify-end gap-2 border-t border-slate-800 pt-3">
        <button
          type="button"
          disabled={loading || saving}
          onClick={handleReset}
          className="flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800/80 px-3 py-2 text-xs font-medium text-slate-300 hover:bg-slate-700 disabled:opacity-50"
        >
          <RotateCcw className="h-3.5 w-3.5" />
          <span>Reset to Defaults</span>
        </button>
        <button
          type="submit"
          disabled={loading || saving}
          className="flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/20 px-4 py-2 text-xs font-semibold text-emerald-200 hover:bg-emerald-500/30 disabled:opacity-50"
        >
          <Save className="h-3.5 w-3.5" />
          <span>{saving ? "Saving..." : "Save & Apply Live"}</span>
        </button>
      </div>
    </form>
  );
}
