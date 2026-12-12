"use client";

import { useEffect, useRef } from "react";
import { DashboardStatusPacket, useRoverStore } from "@/store/useRoverStore";

const DEFAULT_WS_URL = "ws://localhost:8000/ws/dashboard";
const MIN_BACKOFF_MS = 500;
const MAX_BACKOFF_MS = 2000;

/**
 * Manages the persistent WebSocket connection to FastAPI `/ws/dashboard`.
 * Automatically reconnects with exponential backoff (500ms -> 2000ms)
 * and registers an outbound sender in `useRoverStore`.
 */
export function useDashboardSocket(): void {
  const wsRef = useRef<WebSocket | null>(null);
  const backoffRef = useRef<number>(MIN_BACKOFF_MS);
  const reconnectTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const unmountedRef = useRef<boolean>(false);

  useEffect(() => {
    unmountedRef.current = false;
    const wsUrl = process.env.NEXT_PUBLIC_WS_URL || DEFAULT_WS_URL;

    const sendPayload = (payload: Record<string, unknown>): boolean => {
      const ws = wsRef.current;
      if (!ws || ws.readyState !== WebSocket.OPEN) {
        return false;
      }
      try {
        ws.send(JSON.stringify(payload));
        return true;
      } catch {
        return false;
      }
    };

    useRoverStore.getState().setWsSender(sendPayload);

    const connect = () => {
      if (unmountedRef.current) return;

      try {
        const ws = new WebSocket(wsUrl);
        wsRef.current = ws;

        ws.onopen = () => {
          if (unmountedRef.current) {
            ws.close();
            return;
          }
          backoffRef.current = MIN_BACKOFF_MS;
          useRoverStore.getState().setDashboardConnected(true);
        };

        ws.onmessage = (event) => {
          if (typeof event.data !== "string") return;
          try {
            const parsed = JSON.parse(event.data) as DashboardStatusPacket;
            if (parsed && parsed.type === "status") {
              useRoverStore.getState().ingestStatusPacket(parsed);
            }
          } catch {
            // Ignore malformed non-JSON frames
          }
        };

        ws.onerror = () => {
          // Let onclose handle cleanup and reconnect scheduling
        };

        ws.onclose = () => {
          if (wsRef.current === ws) {
            wsRef.current = null;
          }
          useRoverStore.getState().setDashboardConnected(false);

          if (!unmountedRef.current) {
            const delay = backoffRef.current;
            backoffRef.current = Math.min(MAX_BACKOFF_MS, Math.round(delay * 1.5));
            reconnectTimerRef.current = setTimeout(connect, delay);
          }
        };
      } catch {
        useRoverStore.getState().setDashboardConnected(false);
        const delay = backoffRef.current;
        backoffRef.current = Math.min(MAX_BACKOFF_MS, Math.round(delay * 1.5));
        reconnectTimerRef.current = setTimeout(connect, delay);
      }
    };

    connect();

    return () => {
      unmountedRef.current = true;
      useRoverStore.getState().setWsSender(null);
      if (reconnectTimerRef.current) {
        clearTimeout(reconnectTimerRef.current);
        reconnectTimerRef.current = null;
      }
      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
    };
  }, []);
}
