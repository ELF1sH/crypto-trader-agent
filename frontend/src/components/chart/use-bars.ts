"use client";

import {
  useInfiniteQuery,
  useQueries,
  useQuery,
  useQueryClient,
  type InfiniteData,
} from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { fetchCandles, fetchIndicators } from "@/lib/api/queries";
import { INTERVAL_SECONDS, type Candle, type Interval } from "@/lib/api/types";
import { useTicker } from "@/lib/live/hooks";
import { useChannel, useLiveMessages } from "@/lib/live/provider";
import { addPrice, joinPages, mergeBars, openTime, toBar, type Bar } from "./candles";

const PAGE = 1000;
const iso = (seconds: number) => new Date(seconds * 1000).toISOString();

/** Finished candles: a page from the exchange, more pages on request, and new ones as they finish. */
export function useBars(interval: Interval) {
  const cache = useQueryClient();
  const queryKey = useMemo(() => ["candles", interval], [interval]);
  const query = useInfiniteQuery({
    queryKey,
    queryFn: ({ signal, pageParam: end }) => fetchCandles({ interval, end, limit: PAGE }, signal),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (page) =>
      page.length < PAGE
        ? undefined
        : iso(Date.parse(page[0].open_time) / 1000 - INTERVAL_SECONDS[interval]),
    staleTime: Infinity,
    gcTime: 60_000,
  });

  useChannel(`candles:${interval}`);
  useLiveMessages((message) => {
    if (message.channel !== `candles:${interval}`) return;
    if (message.type !== "candle" && message.type !== "snapshot") return;
    // Sent after every new connection. Prices may have been missed before it.
    if (message.type === "snapshot") {
      void cache.invalidateQueries({ queryKey: ["open-candle", interval] });
    }
    const candle = message.data as Candle;
    const newest = cache.getQueryData<InfiniteData<Candle[]>>(queryKey)?.pages[0].at(-1);
    if (!newest) return;
    const step = Date.parse(candle.open_time) - Date.parse(newest.open_time);
    if (step <= 0) return;
    // After a lost connection there is a gap, so everything is read again.
    if (step > INTERVAL_SECONDS[interval] * 1000) void cache.invalidateQueries({ queryKey });
    else {
      cache.setQueryData<InfiniteData<Candle[]>>(queryKey, (old) =>
        old ? { ...old, pages: [[...old.pages[0], candle], ...old.pages.slice(1)] } : old,
      );
    }
  });

  const bars = useMemo(() => joinPages(query.data?.pages ?? []), [query.data]);
  return { ...query, bars };
}

/** The candle that is still open. */
export function useOpenBar(interval: Interval, bars: readonly Bar[]): Bar | null {
  const ticker = useTicker();
  const seconds = ticker ? Date.parse(ticker.time) / 1000 : null;
  const time = seconds === null ? null : openTime(seconds, interval);

  // The part of it that passed before this page was opened.
  const { data: started } = useQuery({
    queryKey: ["open-candle", interval, time],
    enabled: time !== null && interval !== "1m",
    queryFn: async ({ signal }) => {
      const small: Interval = interval === "1d" ? "5m" : "1m";
      const range = { start: iso(time!), limit: PAGE };
      const parts = (await fetchCandles({ ...range, interval: small }, signal)).map(toBar);
      return mergeBars(time!, parts);
    },
    staleTime: Infinity,
  });

  const [current, setCurrent] = useState<Bar | null>(null);
  const [seen, setSeen] = useState<{ ticker: typeof ticker; interval: Interval }>();
  if (ticker && time !== null && (seen?.ticker !== ticker || seen.interval !== interval)) {
    setSeen({ ticker, interval });
    const before = seen?.interval === interval ? current : null;
    setCurrent(addPrice(before, time, Number(ticker.last_price)));
  }

  return useMemo(() => {
    const isFinished =
      current !== null && bars.length > 0 && bars[bars.length - 1].time >= current.time;
    if (!current || isFinished) return null;
    if (started?.time !== current.time) return current;
    return {
      ...current,
      open: started.open,
      high: Math.max(started.high, current.high),
      low: Math.min(started.low, current.low),
      volume: started.volume,
    };
  }, [bars, current, started]);
}

export type IndicatorPoints = Record<string, { time: number; value: number }[]>;

/** Indicator values for all loaded candles, by the name of each line. */
export function useIndicatorPoints(
  interval: Interval,
  names: readonly string[],
  bars: readonly Bar[],
): IndicatorPoints {
  const first = bars[0]?.time;
  const last = bars.at(-1)?.time;
  const results = useQueries({
    queries: names.map((name) => ({
      queryKey: ["indicator", interval, name, first, last],
      enabled: first !== undefined,
      staleTime: Infinity,
      gcTime: 60_000,
      queryFn: async ({ signal }: { signal: AbortSignal }) => {
        const lines: IndicatorPoints = {};
        let start: number | null = first!;
        while (start !== null) {
          const range = { interval, start: iso(start), end: iso(last!), limit: PAGE };
          const { times, values } = await fetchIndicators({ ...range, names: name }, signal);
          for (const [line, numbers] of Object.entries(values)) {
            const points = (lines[line] ??= []);
            numbers.forEach((value, index) => {
              if (value === null) return;
              points.push({ time: Date.parse(times[index]) / 1000, value: Number(value) });
            });
          }
          const reached = Date.parse(times.at(-1) ?? "") / 1000;
          const isMore = times.length === PAGE && reached < last!;
          start = isMore ? reached + INTERVAL_SECONDS[interval] : null;
        }
        return lines;
      },
    })),
    combine: onlyData,
  });

  // The old lines stay until the new ones have arrived, so nothing flickers once a minute.
  const id = `${interval}|${names.join()}`;
  const [shown, setShown] = useState<{ id: string; lines: IndicatorPoints }>({ id: "", lines: {} });
  const isReady = results.every((result) => result !== undefined);
  const [used, setUsed] = useState<typeof results>();
  if (isReady && (used !== results || shown.id !== id)) {
    setUsed(results);
    setShown({ id, lines: Object.assign({}, ...results) as IndicatorPoints });
  }
  return shown.id.startsWith(`${interval}|`) ? shown.lines : EMPTY;
}

const EMPTY: IndicatorPoints = {};
// Outside of the hook, so the lines are compared again only when one of them has changed.
const onlyData = (results: { data?: IndicatorPoints }[]) => results.map(({ data }) => data);
