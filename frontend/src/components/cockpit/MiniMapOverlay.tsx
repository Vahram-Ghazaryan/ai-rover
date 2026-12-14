"use client";

import { memo, useCallback, useEffect, useRef } from "react";
import { Compass, RotateCcw, Target, X } from "lucide-react";
import { PlannerAlgorithm, useRoverStore } from "@/store/useRoverStore";

const CANVAS_SIZE = 220;

export const MiniMapOverlay = memo(function MiniMapOverlay() {
  const planner = useRoverStore((s) => s.planner);
  const sendSetGoal = useRoverStore((s) => s.sendSetGoal);
  const sendClearGoal = useRoverStore((s) => s.sendClearGoal);
  const sendPlannerAlgorithm = useRoverStore((s) => s.sendPlannerAlgorithm);
  const sendResetMap = useRoverStore((s) => s.sendResetMap);

  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  // Convert world (x, y) meters -> canvas (px, py) with +X up (forward) and +Y left
  const worldToCanvas = useCallback(
    (wx: number, wy: number): [number, number] => {
      const extent = planner.halfExtentM || 4.0;
      const px = (0.5 - wy / (2 * extent)) * CANVAS_SIZE;
      const py = (0.5 - wx / (2 * extent)) * CANVAS_SIZE;
      return [px, py];
    },
    [planner.halfExtentM]
  );

  // Convert canvas (px, py) -> world (x, y) meters
  const canvasToWorld = useCallback(
    (px: number, py: number): [number, number] => {
      const extent = planner.halfExtentM || 4.0;
      const wy = (0.5 - px / CANVAS_SIZE) * (2 * extent);
      const wx = (0.5 - py / CANVAS_SIZE) * (2 * extent);
      return [Number(wx.toFixed(2)), Number(wy.toFixed(2))];
    },
    [planner.halfExtentM]
  );

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const { gridCells, cellSizeM, halfExtentM, pose, freeCells, occupiedCells, path, goal } =
      planner;
    const cellPx = Math.max(1.5, (cellSizeM / (2 * halfExtentM)) * CANVAS_SIZE);

    // Background
    ctx.fillStyle = "#020617";
    ctx.fillRect(0, 0, CANVAS_SIZE, CANVAS_SIZE);

    // Subtle 1m grid lines
    ctx.strokeStyle = "rgba(51, 65, 85, 0.35)";
    ctx.lineWidth = 1;
    const stepPx = CANVAS_SIZE / (2 * halfExtentM);
    for (let i = 1; i < 2 * halfExtentM; i++) {
      const p = i * stepPx;
      ctx.beginPath();
      ctx.moveTo(p, 0);
      ctx.lineTo(p, CANVAS_SIZE);
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(0, p);
      ctx.lineTo(CANVAS_SIZE, p);
      ctx.stroke();
    }

    // Free cells
    ctx.fillStyle = "rgba(30, 41, 59, 0.75)";
    for (const [gx, gy] of freeCells) {
      const wx = (gx + 0.5) * cellSizeM - halfExtentM;
      const wy = (gy + 0.5) * cellSizeM - halfExtentM;
      const [px, py] = worldToCanvas(wx, wy);
      ctx.fillRect(px - cellPx * 0.5, py - cellPx * 0.5, cellPx * 1.4, cellPx * 1.4);
    }

    // Occupied cells
    ctx.fillStyle = "rgba(244, 63, 94, 0.85)";
    for (const [gx, gy] of occupiedCells) {
      const wx = (gx + 0.5) * cellSizeM - halfExtentM;
      const wy = (gy + 0.5) * cellSizeM - halfExtentM;
      const [px, py] = worldToCanvas(wx, wy);
      ctx.fillRect(px - cellPx * 0.6, py - cellPx * 0.6, cellPx * 1.5, cellPx * 1.5);
    }

    // Planned path
    if (path.length > 1) {
      ctx.strokeStyle = "#38bdf8";
      ctx.lineWidth = 2;
      ctx.beginPath();
      path.forEach(([wx, wy], idx) => {
        const [px, py] = worldToCanvas(wx, wy);
        if (idx === 0) ctx.moveTo(px, py);
        else ctx.lineTo(px, py);
      });
      ctx.stroke();
    }

    // Goal marker
    if (goal) {
      const [gx, gy] = worldToCanvas(goal.x, goal.y);
      ctx.strokeStyle = "#10b981";
      ctx.lineWidth = 1.8;
      ctx.beginPath();
      ctx.arc(gx, gy, 6, 0, Math.PI * 2);
      ctx.stroke();
      ctx.fillStyle = "#10b981";
      ctx.beginPath();
      ctx.arc(gx, gy, 2.5, 0, Math.PI * 2);
      ctx.fill();
    }

    // Rover pose triangle (+X up, +Y left -> canvas angle = -pose.theta - pi/2)
    const [rx, ry] = worldToCanvas(pose.x, pose.y);
    ctx.save();
    ctx.translate(rx, ry);
    ctx.rotate(-pose.theta - Math.PI / 2);
    ctx.fillStyle = "#f59e0b";
    ctx.beginPath();
    ctx.moveTo(7, 0);
    ctx.lineTo(-5, -4.5);
    ctx.lineTo(-3, 0);
    ctx.lineTo(-5, 4.5);
    ctx.closePath();
    ctx.fill();
    ctx.restore();

    // Suppress unused warning for gridCells
    void gridCells;
  }, [planner, worldToCanvas]);

  const handleCanvasClick = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const px = ((e.clientX - rect.left) / rect.width) * CANVAS_SIZE;
    const py = ((e.clientY - rect.top) / rect.height) * CANVAS_SIZE;
    const [wx, wy] = canvasToWorld(px, py);
    sendSetGoal(wx, wy, planner.algorithm);
  };

  const handleAlgoChange = (algo: PlannerAlgorithm) => {
    sendPlannerAlgorithm(algo);
  };

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/75 p-3">
      <div className="mb-2 flex items-center justify-between">
        <div className="flex items-center gap-1.5">
          <Compass className="h-3.5 w-3.5 text-sky-400" />
          <span className="text-xs font-semibold uppercase tracking-wider text-slate-200">
            Odometry Map
          </span>
        </div>

        <div className="flex items-center gap-1">
          {(["astar", "dijkstra"] as const).map((algo) => (
            <button
              key={algo}
              type="button"
              onClick={() => handleAlgoChange(algo)}
              className={`rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase transition-colors ${
                planner.algorithm === algo
                  ? "bg-sky-500/20 text-sky-300 ring-1 ring-sky-500/40"
                  : "bg-slate-800 text-slate-400 hover:text-slate-200"
              }`}
            >
              {algo === "astar" ? "A*" : "Dijkstra"}
            </button>
          ))}
          {planner.goal && (
            <button
              type="button"
              onClick={sendClearGoal}
              className="rounded bg-slate-800 p-1 text-slate-400 hover:text-rose-400"
              title="Clear Goal"
            >
              <X className="h-3 w-3" />
            </button>
          )}
          <button
            type="button"
            onClick={sendResetMap}
            className="rounded bg-slate-800 p-1 text-slate-400 hover:text-slate-100"
            title="Reset Odometry Map"
          >
            <RotateCcw className="h-3 w-3" />
          </button>
        </div>
      </div>

      <div className="relative flex justify-center">
        <canvas
          ref={canvasRef}
          width={CANVAS_SIZE}
          height={CANVAS_SIZE}
          onClick={handleCanvasClick}
          className="h-[190px] w-[190px] cursor-crosshair rounded-lg border border-slate-800 bg-slate-950"
          title="Click anywhere on map to set navigation goal"
        />
        <span className="pointer-events-none absolute left-1/2 top-1 -translate-x-1/2 font-mono text-[9px] text-slate-500">
          FWD
        </span>
      </div>

      <div className="mt-2 flex items-center justify-between font-mono text-[10px] text-slate-400">
        <span>
          ({planner.pose.x.toFixed(2)}, {planner.pose.y.toFixed(2)})m
        </span>
        {planner.goal ? (
          <span
            className={`flex items-center gap-1 ${
              planner.goalReached ? "text-emerald-400" : "text-sky-300"
            }`}
          >
            <Target className="h-3 w-3" />
            {planner.goalReached
              ? "GOAL REACHED"
              : `(${planner.goal.x.toFixed(1)}, ${planner.goal.y.toFixed(1)})`}
          </span>
        ) : (
          <span className="text-slate-500">Click map for goal</span>
        )}
      </div>
    </div>
  );
});
