"use client";

import { useQueryClient } from "@tanstack/react-query";
import { createContext, use, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { applyMessage } from "./apply";
import { LiveConnection, type LiveState } from "./connection";
import type { LiveMessage } from "./messages";

type Listener = (message: LiveMessage) => void;

interface Live {
  use: (channel: string) => () => void;
  listen: (listener: Listener) => () => void;
}

const LiveContext = createContext<Live | null>(null);
const LiveStateContext = createContext<LiveState>("connecting");

export function LiveProvider({ children }: { children: ReactNode }) {
  const cache = useQueryClient();
  const [state, setState] = useState<LiveState>("connecting");
  const [listeners] = useState(() => new Set<Listener>());
  const [connection] = useState(
    () =>
      new LiveConnection({
        onState: setState,
        onMessage: (message) => {
          applyMessage(cache, message);
          listeners.forEach((listener) => listener(message));
        },
      }),
  );

  useEffect(() => {
    const onVisibility = () => connection.setHidden(document.hidden);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      connection.close();
    };
  }, [connection]);

  const live = useMemo<Live>(
    () => ({
      use: (channel) => connection.use(channel),
      listen: (listener) => {
        listeners.add(listener);
        return () => listeners.delete(listener);
      },
    }),
    [connection, listeners],
  );

  return (
    <LiveContext value={live}>
      <LiveStateContext value={state}>{children}</LiveStateContext>
    </LiveContext>
  );
}

function useLive(): Live {
  const live = use(LiveContext);
  if (!live) throw new Error("LiveProvider is missing");
  return live;
}

export const useLiveState = () => use(LiveStateContext);

/** Keeps a channel open while the component is on the page. */
export function useChannel(channel: string): void {
  const live = useLive();
  useEffect(() => live.use(channel), [live, channel]);
}

/** Calls the newest version of the listener for every live message. */
export function useLiveMessages(listener: Listener): void {
  const live = useLive();
  const newest = useRef(listener);
  useEffect(() => {
    newest.current = listener;
  });
  useEffect(() => live.listen((message) => newest.current(message)), [live]);
}
