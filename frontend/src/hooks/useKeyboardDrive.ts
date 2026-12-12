"use client";

import { useEffect, useRef } from "react";
import { DriveDirection, useRoverStore } from "@/store/useRoverStore";

const KEY_TO_DIRECTION: Record<string, DriveDirection> = {
  KeyW: "forward",
  ArrowUp: "forward",
  KeyS: "backward",
  ArrowDown: "backward",
  KeyA: "left",
  ArrowLeft: "left",
  KeyD: "right",
  ArrowRight: "right",
};

function isEditableTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  const tag = target.tagName;
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") {
    return true;
  }
  return target.isContentEditable;
}

/**
 * Handles WASD / Arrow keyboard driving for `MANUAL` mode.
 * Sends immediate stop on keyup, window.blur, or tab visibility loss.
 */
export function useKeyboardDrive(): void {
  const pressedOrderRef = useRef<DriveDirection[]>([]);
  const lastSentDirRef = useRef<DriveDirection>("stop");

  useEffect(() => {
    const computeActiveDirection = (): DriveDirection => {
      const order = pressedOrderRef.current;
      return order.length > 0 ? order[order.length - 1] : "stop";
    };

    const dispatchDirection = (dir: DriveDirection) => {
      const state = useRoverStore.getState();
      state.setActiveKeys(dir === "stop" ? [] : [...pressedOrderRef.current]);
      if (state.control.mode !== "MANUAL") {
        lastSentDirRef.current = "stop";
        return;
      }
      const speed = dir === "stop" ? 0 : state.control.maxThrottle;
      state.sendManualInput(dir, speed);
      lastSentDirRef.current = dir;
    };

    const stopAll = () => {
      if (pressedOrderRef.current.length === 0 && lastSentDirRef.current === "stop") {
        return;
      }
      pressedOrderRef.current = [];
      const state = useRoverStore.getState();
      state.setActiveKeys([]);
      if (state.control.mode === "MANUAL") {
        state.sendManualInput("stop", 0);
      }
      lastSentDirRef.current = "stop";
    };

    const handleKeyDown = (event: KeyboardEvent) => {
      if (isEditableTarget(event.target)) return;
      const dir = KEY_TO_DIRECTION[event.code];
      if (!dir) return;

      event.preventDefault();
      if (event.repeat) return;

      if (!pressedOrderRef.current.includes(dir)) {
        pressedOrderRef.current = [...pressedOrderRef.current, dir];
      }
      dispatchDirection(computeActiveDirection());
    };

    const handleKeyUp = (event: KeyboardEvent) => {
      const dir = KEY_TO_DIRECTION[event.code];
      if (!dir) return;

      pressedOrderRef.current = pressedOrderRef.current.filter((d) => d !== dir);
      dispatchDirection(computeActiveDirection());
    };

    const handleVisibilityChange = () => {
      if (document.hidden) {
        stopAll();
      }
    };

    // Keep-alive 10 Hz resend while a key is held so backend staleness timeout never triggers
    const keepAliveId = setInterval(() => {
      const dir = computeActiveDirection();
      if (dir !== "stop") {
        const state = useRoverStore.getState();
        if (state.control.mode === "MANUAL") {
          state.sendManualInput(dir, state.control.maxThrottle);
        }
      }
    }, 100);

    window.addEventListener("keydown", handleKeyDown);
    window.addEventListener("keyup", handleKeyUp);
    window.addEventListener("blur", stopAll);
    document.addEventListener("visibilitychange", handleVisibilityChange);

    return () => {
      clearInterval(keepAliveId);
      window.removeEventListener("keydown", handleKeyDown);
      window.removeEventListener("keyup", handleKeyUp);
      window.removeEventListener("blur", stopAll);
      document.removeEventListener("visibilitychange", handleVisibilityChange);
      stopAll();
    };
  }, []);
}
