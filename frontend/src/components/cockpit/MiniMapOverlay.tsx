"use client";

import { memo, useCallback, useEffect, useRef, useState } from "react";
import { Compass, CheckCircle2, Maximize2, Minimize2, RotateCcw, Target, X } from "lucide-react";
import { PlannerAlgorithm, useRoverStore } from "@/store/useRoverStore";

const COMPACT_SIZE = 280;
const EXPANDED_SIZE = 720;
const MIN_ZOOM = 0.5;
const MAX_ZOOM = 5.0;

interface MapCanvasProps {
  canvasSize: number;
  expanded?: boolean;
}

const OdometryMapCanvas = memo(function OdometryMapCanvas({
  canvasSize,
  expanded = false,
}: MapCanvasProps) {
  const planner = useRoverStore((s) => s.planner);
  const sendSetGoal = useRoverStore((s) => s.sendSetGoal);

  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const dragRef = useRef<{
    active: boolean;
    moved: boolean;
    startX: number;
    startY: number;
    origPanX: number;
    origPanY: number;
  }>({ active: false, moved: false, startX: 0, startY: 0, origPanX: 0, origPanY: 0 });

  const worldToCanvas = useCallback(
    (wx: number, wy: number): [number, number] => {
      const extent = planner.halfExtentM || 8.0;
      const basePx = (0.5 - wy / (2 * extent)) * canvasSize;
      const basePy = (0.5 - wx / (2 * extent)) * canvasSize;
      const px = (basePx - canvasSize / 2) * zoom + canvasSize / 2 + pan.x;
      const py = (basePy - canvasSize / 2) * zoom + canvasSize / 2 + pan.y;
      return [px, py];
    },
    [planner.halfExtentM, canvasSize, zoom, pan.x, pan.y]
  );

  const canvasToWorld = useCallback(
    (px: number, py: number): [number, number] => {
      const extent = planner.halfExtentM || 8.0;
      const basePx = (px - canvasSize / 2 - pan.x) / zoom + canvasSize / 2;
      const basePy = (py - canvasSize / 2 - pan.y) / zoom + canvasSize / 2;
      const wy = (0.5 - basePx / canvasSize) * (2 * extent);
      const wx = (0.5 - basePy / canvasSize) * (2 * extent);
      return [Number(wx.toFixed(2)), Number(wy.toFixed(2))];
    },
    [planner.halfExtentM, canvasSize, zoom, pan.x, pan.y]
  );

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    const handleWheel = (e: WheelEvent) => {
      e.preventDefault();
      e.stopPropagation();

      const rect = canvas.getBoundingClientRect();
      const cursorX = ((e.clientX - rect.left) / rect.width) * canvasSize;
      const cursorY = ((e.clientY - rect.top) / rect.height) * canvasSize;

      const factor = e.deltaY < 0 ? 1.15 : 1 / 1.15;
      setZoom((prevZoom) => {
        const nextZoom = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, prevZoom * factor));
        const scale = nextZoom / prevZoom;
        setPan((prevPan) => ({
          x: cursorX - canvasSize / 2 - (cursorX - canvasSize / 2 - prevPan.x) * scale,
          y: cursorY - canvasSize / 2 - (cursorY - canvasSize / 2 - prevPan.y) * scale,
        }));
        return nextZoom;
      });
    };

    canvas.addEventListener("wheel", handleWheel, { passive: false });
    return () => {
      canvas.removeEventListener("wheel", handleWheel);
    };
  }, [canvasSize]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const { gridCells, cellSizeM, halfExtentM, pose, freeCells, occupiedCells, path, goal } =
      planner;
    const extent = halfExtentM || 8.0;
    const cellPx = Math.max(1.5, (cellSizeM / (2 * extent)) * canvasSize * zoom);

    ctx.fillStyle = "#f8fafc";
    ctx.fillRect(0, 0, canvasSize, canvasSize);

    // 1m world grid across full visible canvas
    ctx.strokeStyle = "#e2e8f0";
    ctx.lineWidth = 1;
    const [topWorldX, leftWorldY] = canvasToWorld(0, 0);
    const [bottomWorldX, rightWorldY] = canvasToWorld(canvasSize, canvasSize);
    const minWorldY = Math.floor(Math.min(leftWorldY, rightWorldY));
    const maxWorldY = Math.ceil(Math.max(leftWorldY, rightWorldY));
    const minWorldX = Math.floor(Math.min(topWorldX, bottomWorldX));
    const maxWorldX = Math.ceil(Math.max(topWorldX, bottomWorldX));

    for (let my = minWorldY; my <= maxWorldY; my++) {
      const [px] = worldToCanvas(0, my);
      ctx.beginPath();
      ctx.moveTo(px, 0);
      ctx.lineTo(px, canvasSize);
      ctx.stroke();
    }
    for (let mx = minWorldX; mx <= maxWorldX; mx++) {
      const [, py] = worldToCanvas(mx, 0);
      ctx.beginPath();
      ctx.moveTo(0, py);
      ctx.lineTo(canvasSize, py);
      ctx.stroke();
    }

    // Subtle dashed outline for occupancy grid bounds
    const [bx1, by1] = worldToCanvas(extent, extent);
    const [bx2, by2] = worldToCanvas(-extent, -extent);
    ctx.save();
    ctx.strokeStyle = "#cbd5e1";
    ctx.setLineDash([5, 5]);
    ctx.lineWidth = 1.25;
    ctx.strokeRect(bx1, by1, bx2 - bx1, by2 - by1);
    ctx.restore();

    // Origin crosshairs
    const [ox, oy] = worldToCanvas(0, 0);
    ctx.strokeStyle = "#94a3b8";
    ctx.lineWidth = 1.25;
    ctx.beginPath();
    ctx.moveTo(ox - 7, oy);
    ctx.lineTo(ox + 7, oy);
    ctx.moveTo(ox, oy - 7);
    ctx.lineTo(ox, oy + 7);
    ctx.stroke();

    // Free cells
    ctx.fillStyle = "rgba(148, 163, 184, 0.24)";
    for (const [gx, gy] of freeCells) {
      const wx = (gx + 0.5) * cellSizeM - extent;
      const wy = (gy + 0.5) * cellSizeM - extent;
      const [px, py] = worldToCanvas(wx, wy);
      ctx.fillRect(px - cellPx * 0.5, py - cellPx * 0.5, cellPx * 1.4, cellPx * 1.4);
    }

    // Occupied cells
    ctx.fillStyle = "rgba(225, 29, 72, 0.85)";
    for (const [gx, gy] of occupiedCells) {
      const wx = (gx + 0.5) * cellSizeM - extent;
      const wy = (gy + 0.5) * cellSizeM - extent;
      const [px, py] = worldToCanvas(wx, wy);
      ctx.fillRect(px - cellPx * 0.6, py - cellPx * 0.6, cellPx * 1.5, cellPx * 1.5);
    }

    // Planned path
    if (path.length > 1) {
      ctx.strokeStyle = "#0284c7";
      ctx.lineWidth = expanded ? 3 : 2;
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
      ctx.strokeStyle = "#059669";
      ctx.lineWidth = expanded ? 3 : 2;
      ctx.beginPath();
      ctx.arc(gx, gy, expanded ? 10 : 6, 0, Math.PI * 2);
      ctx.stroke();
      ctx.fillStyle = "#059669";
      ctx.beginPath();
      ctx.arc(gx, gy, expanded ? 4 : 2.5, 0, Math.PI * 2);
      ctx.fill();
    }

    // Rover pose triangle (+X up, +Y left -> canvas angle = -pose.theta - pi/2)
    const [rx, ry] = worldToCanvas(pose.x, pose.y);
    const scale = expanded ? 1.5 : 1.0;
    ctx.save();
    ctx.translate(rx, ry);
    ctx.rotate(-pose.theta - Math.PI / 2);
    ctx.fillStyle = "#d97706";
    ctx.beginPath();
    ctx.moveTo(8 * scale, 0);
    ctx.lineTo(-5.5 * scale, -5 * scale);
    ctx.lineTo(-3 * scale, 0);
    ctx.lineTo(-5.5 * scale, 5 * scale);
    ctx.closePath();
    ctx.fill();
    ctx.restore();

    void gridCells;
  }, [planner, worldToCanvas, canvasToWorld, canvasSize, zoom, expanded]);

  const handlePointerDown = (e: React.PointerEvent<HTMLCanvasElement>) => {
    if (e.button !== 0) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    dragRef.current = {
      active: true,
      moved: false,
      startX: e.clientX,
      startY: e.clientY,
      origPanX: pan.x,
      origPanY: pan.y,
    };
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLCanvasElement>) => {
    if (!dragRef.current.active) return;
    const dx = e.clientX - dragRef.current.startX;
    const dy = e.clientY - dragRef.current.startY;
    if (Math.hypot(dx, dy) > 4) {
      dragRef.current.moved = true;
    }
    if (dragRef.current.moved) {
      const rect = e.currentTarget.getBoundingClientRect();
      const scaleX = canvasSize / rect.width;
      const scaleY = canvasSize / rect.height;
      setPan({
        x: dragRef.current.origPanX + dx * scaleX,
        y: dragRef.current.origPanY + dy * scaleY,
      });
    }
  };

  const handlePointerUp = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const wasDrag = dragRef.current.moved;
    dragRef.current.active = false;
    dragRef.current.moved = false;
    if (e.currentTarget.hasPointerCapture(e.pointerId)) {
      e.currentTarget.releasePointerCapture(e.pointerId);
    }

    if (!wasDrag) {
      const rect = e.currentTarget.getBoundingClientRect();
      const px = ((e.clientX - rect.left) / rect.width) * canvasSize;
      const py = ((e.clientY - rect.top) / rect.height) * canvasSize;
      const [wx, wy] = canvasToWorld(px, py);
      sendSetGoal(wx, wy, planner.algorithm);
    }
  };

  const handleResetView = () => {
    setZoom(1);
    setPan({ x: 0, y: 0 });
  };

  return (
    <div className={`relative flex justify-center ${expanded ? "min-h-0 flex-1 items-center" : ""}`}>
      <canvas
        ref={canvasRef}
        width={canvasSize}
        height={canvasSize}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onPointerCancel={handlePointerUp}
        className={`aspect-square cursor-grab rounded-xl border border-slate-200 bg-slate-50 shadow-inner active:cursor-grabbing ${
          expanded ? "h-full max-h-full w-auto max-w-full" : "w-full max-w-[290px]"
        }`}
        title="Scroll to zoom, drag to pan, click to set navigation goal"
      />
      <span className="pointer-events-none absolute left-1/2 top-2 -translate-x-1/2 rounded bg-white/90 px-1.5 py-0.5 font-mono text-[9px] font-semibold text-slate-400 shadow-sm">
        FWD
      </span>
      {(zoom !== 1 || pan.x !== 0 || pan.y !== 0) && (
        <button
          type="button"
          onClick={handleResetView}
          className="absolute bottom-2 right-2 rounded-md border border-slate-200 bg-white/95 px-2 py-0.5 font-mono text-[10px] font-semibold text-slate-600 shadow-sm hover:bg-white hover:text-slate-900"
          title="Reset zoom and pan"
        >
          {zoom.toFixed(1)}x ↺
        </button>
      )}
    </div>
  );
});

export const MiniMapOverlay = memo(function MiniMapOverlay() {
  const planner = useRoverStore((s) => s.planner);
  const sendClearGoal = useRoverStore((s) => s.sendClearGoal);
  const sendPlannerAlgorithm = useRoverStore((s) => s.sendPlannerAlgorithm);
  const sendResetMap = useRoverStore((s) => s.sendResetMap);
  const [expanded, setExpanded] = useState(false);
  const [goalModalOpen, setGoalModalOpen] = useState(false);
  const prevGoalReachedRef = useRef(planner.goalReached);

  useEffect(() => {
    if (planner.goalReached && !prevGoalReachedRef.current) {
      setGoalModalOpen(true);
    }
    if (!planner.goalReached) {
      setGoalModalOpen(false);
    }
    prevGoalReachedRef.current = planner.goalReached;
  }, [planner.goalReached]);

  useEffect(() => {
    if (!expanded && !goalModalOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setGoalModalOpen(false);
        setExpanded(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [expanded, goalModalOpen]);

  const handleAlgoChange = (algo: PlannerAlgorithm) => {
    sendPlannerAlgorithm(algo);
  };

  const renderHeader = (isModal: boolean) => (
    <div className="mb-2.5 flex items-center justify-between gap-2">
      <div className="flex items-center gap-1.5">
        <Compass className="h-4 w-4 text-sky-600" />
        <span className="text-[11px] font-bold uppercase tracking-wider text-slate-700">
          Odometry Map
        </span>
      </div>

      <div className="flex items-center gap-1">
        {(["astar", "dijkstra"] as const).map((algo) => (
          <button
            key={algo}
            type="button"
            onClick={() => handleAlgoChange(algo)}
            className={`rounded-md px-2 py-0.5 font-mono text-[10px] font-semibold uppercase transition-colors ${
              planner.algorithm === algo
                ? "border border-sky-200 bg-sky-50 text-sky-700"
                : "border border-slate-200 bg-slate-50 text-slate-500 hover:bg-slate-100 hover:text-slate-800"
            }`}
          >
            {algo === "astar" ? "A*" : "Dijkstra"}
          </button>
        ))}
        {planner.goal && (
          <button
            type="button"
            onClick={sendClearGoal}
            className="rounded-md border border-slate-200 bg-slate-50 p-1 text-slate-500 hover:border-rose-200 hover:bg-rose-50 hover:text-rose-600"
            title="Clear Goal"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        )}
        <button
          type="button"
          onClick={sendResetMap}
          className="rounded-md border border-slate-200 bg-slate-50 p-1 text-slate-500 hover:bg-slate-100 hover:text-slate-900"
          title="Reset Odometry Map"
        >
          <RotateCcw className="h-3.5 w-3.5" />
        </button>
        <button
          type="button"
          onClick={() => setExpanded(!isModal)}
          className="rounded-md border border-slate-200 bg-slate-50 p-1 text-slate-600 hover:border-sky-200 hover:bg-sky-50 hover:text-sky-700"
          title={isModal ? "Close Fullscreen Map (Esc)" : "Expand Map Fullscreen"}
        >
          {isModal ? <Minimize2 className="h-3.5 w-3.5" /> : <Maximize2 className="h-3.5 w-3.5" />}
        </button>
      </div>
    </div>
  );

  const renderFooter = () => (
    <div className="mt-2.5 flex items-center justify-between font-mono text-[10px] text-slate-500">
      <span>
        Pose: ({planner.pose.x.toFixed(2)}, {planner.pose.y.toFixed(2)})m
      </span>
      {planner.goal ? (
        <span
          className={`flex items-center gap-1 font-semibold ${
            planner.goalReached ? "text-emerald-600" : "text-sky-600"
          }`}
        >
          <Target className="h-3 w-3" />
          {planner.goalReached
            ? "GOAL REACHED"
            : `(${planner.goal.x.toFixed(1)}, ${planner.goal.y.toFixed(1)})`}
        </span>
      ) : (
        <span className="text-slate-400">Scroll zoom · Drag pan · Click goal</span>
      )}
    </div>
  );

  return (
    <>
      <div className="card-surface p-3.5">
        {renderHeader(false)}
        <OdometryMapCanvas canvasSize={COMPACT_SIZE} />
        {renderFooter()}
      </div>

      {expanded && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/25 p-4 backdrop-blur-sm md:p-8"
          onClick={() => setExpanded(false)}
        >
          <div
            className="card-surface flex h-full max-h-[88vh] w-full max-w-4xl flex-col p-5 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            {renderHeader(true)}
            <OdometryMapCanvas canvasSize={EXPANDED_SIZE} expanded />
            {renderFooter()}
          </div>
        </div>
      )}

      {goalModalOpen && (
        <div
          className="fixed inset-0 z-[60] flex items-center justify-center bg-slate-900/25 p-4 backdrop-blur-sm"
          onClick={() => setGoalModalOpen(false)}
        >
          <div
            className="card-surface flex w-full max-w-sm flex-col items-center gap-3 p-6 text-center shadow-2xl"
            onClick={(e) => e.stopPropagation()}
            role="dialog"
            aria-modal="true"
            aria-labelledby="goal-reached-title"
          >
            <div className="flex h-12 w-12 items-center justify-center rounded-2xl border border-emerald-200 bg-emerald-50 text-emerald-600">
              <CheckCircle2 className="h-6 w-6" />
            </div>
            <div>
              <h3 id="goal-reached-title" className="text-base font-bold text-slate-900">
                Target Reached!
              </h3>
              <p className="mt-1 text-xs text-slate-500">
                The rover has arrived at the target destination and switched to{" "}
                <span className="font-mono font-semibold text-rose-600">STOP</span> mode.
              </p>
              {planner.goal && (
                <div className="mt-2 inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 font-mono text-[11px] font-medium text-slate-700">
                  <Target className="h-3.5 w-3.5 text-emerald-600" />
                  <span>
                    ({planner.goal.x.toFixed(2)}, {planner.goal.y.toFixed(2)}) m
                  </span>
                </div>
              )}
            </div>
            <div className="mt-1 flex w-full gap-2">
              <button
                type="button"
                onClick={() => {
                  sendClearGoal();
                  setGoalModalOpen(false);
                }}
                className="flex-1 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
              >
                Clear Goal
              </button>
              <button
                type="button"
                onClick={() => setGoalModalOpen(false)}
                className="flex-1 rounded-xl border border-emerald-600 bg-emerald-600 px-3.5 py-2 text-xs font-semibold text-white shadow-sm hover:bg-emerald-700"
              >
                OK
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
});
