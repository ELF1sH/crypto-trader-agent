"use client";

import { useCallback, useRef, useSyncExternalStore } from "react";

/** The current time in milliseconds, which moves in steps. Null on the server. */
export function useNow(stepMs = 1_000): number | null {
  const now = useRef<number | null>(null);
  const subscribe = useCallback(
    (onChange: () => void) => {
      const move = () => {
        now.current = Math.floor(Date.now() / stepMs) * stepMs;
        onChange();
      };
      move();
      const timer = setInterval(move, stepMs);
      return () => clearInterval(timer);
    },
    [stepMs],
  );
  return useSyncExternalStore(
    subscribe,
    () => now.current,
    () => null,
  );
}
