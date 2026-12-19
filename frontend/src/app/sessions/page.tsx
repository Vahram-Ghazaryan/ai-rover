"use client";

import { useCallback, useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import {
  deleteSession,
  fetchModels,
  fetchSessions,
  fetchSessionTelemetry,
  SessionItem,
  SessionTelemetryResponse,
} from "@/lib/api";
import { SessionTable } from "@/components/sessions/SessionTable";
import { TelemetryReplay } from "@/components/sessions/TelemetryReplay";
import { DatasetSummaryCard } from "@/components/sessions/DatasetSummaryCard";

const PAGE_LIMIT = 15;

export default function SessionsPage() {
  const [sessions, setSessions] = useState<SessionItem[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [modelNamesById, setModelNamesById] = useState<Record<string, string>>({});
  const [loadingList, setLoadingList] = useState(true);

  const [selectedSession, setSelectedSession] = useState<SessionItem | null>(null);
  const [replayData, setReplayData] = useState<SessionTelemetryResponse | null>(null);
  const [loadingReplay, setLoadingReplay] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const loadList = useCallback(async (targetOffset: number) => {
    setLoadingList(true);
    setErrorMsg(null);
    try {
      const [sessRes, models] = await Promise.all([
        fetchSessions(PAGE_LIMIT, targetOffset),
        fetchModels().catch(() => []),
      ]);
      const nameMap: Record<string, string> = {};
      for (const m of models) {
        nameMap[m.id] = `${m.name} (${m.version})`;
      }
      setModelNamesById(nameMap);
      setSessions(sessRes.items);
      setTotal(sessRes.total);
      setOffset(targetOffset);

      if (sessRes.items.length > 0) {
        setSelectedSession((prev) => {
          if (prev && sessRes.items.some((s) => s.id === prev.id)) return prev;
          return sessRes.items[0];
        });
      } else {
        setSelectedSession(null);
        setReplayData(null);
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load sessions");
    } finally {
      setLoadingList(false);
    }
  }, []);

  useEffect(() => {
    void loadList(0);
  }, [loadList]);

  useEffect(() => {
    if (!selectedSession) return;
    let cancelled = false;
    setLoadingReplay(true);
    fetchSessionTelemetry(selectedSession.id)
      .then((data) => {
        if (!cancelled) setReplayData(data);
      })
      .catch((err) => {
        if (!cancelled) {
          setErrorMsg(err instanceof Error ? err.message : "Failed to load telemetry");
        }
      })
      .finally(() => {
        if (!cancelled) setLoadingReplay(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedSession]);

  const handleDelete = async (sessionId: string, deleteFiles: boolean) => {
    setErrorMsg(null);
    try {
      await deleteSession(sessionId, deleteFiles);
      await loadList(offset);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to delete session");
    }
  };

  return (
    <div className="h-full overflow-y-auto p-4 md:p-6">
      <div className="mx-auto flex max-w-7xl flex-col gap-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-lg font-bold tracking-tight text-slate-900">
              Sessions, Telemetry Replay &amp; Datasets
            </h1>
            <p className="text-xs text-slate-500">
              Inspect 4 Hz PostgreSQL telemetry, HC-SR04 safety events, and 10 Hz training datasets.
            </p>
          </div>
          <button
            type="button"
            onClick={() => void loadList(offset)}
            className="flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 shadow-sm transition-colors hover:bg-slate-50"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            <span>Refresh</span>
          </button>
        </div>

        {errorMsg && (
          <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-medium text-rose-700">
            {errorMsg}
          </div>
        )}

        <SessionTable
          sessions={sessions}
          total={total}
          limit={PAGE_LIMIT}
          offset={offset}
          selectedId={selectedSession?.id ?? null}
          modelNamesById={modelNamesById}
          loading={loadingList}
          onSelect={(s) => setSelectedSession(s)}
          onPageChange={(nextOffset) => void loadList(nextOffset)}
          onDelete={handleDelete}
        />

        {selectedSession && (
          <>
            <TelemetryReplay
              telemetry={replayData?.telemetry ?? []}
              safetyEvents={replayData?.safety_events ?? []}
              loading={loadingReplay}
            />
            <DatasetSummaryCard
              datasetPath={replayData?.session.dataset_path ?? selectedSession.dataset_path}
              summary={replayData?.dataset_summary ?? null}
            />
          </>
        )}
      </div>
    </div>
  );
}
