import { INTERVAL_SECONDS, type Candle, type Interval } from "@/lib/api/types";

export interface Bar {
  /** Opening time in seconds. */
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

// A canvas needs plain numbers. They are only drawn, never used to calculate money.
export const toBar = (candle: Candle): Bar => ({
  time: Date.parse(candle.open_time) / 1000,
  open: Number(candle.open),
  high: Number(candle.high),
  low: Number(candle.low),
  close: Number(candle.close),
  volume: Number(candle.volume ?? 0),
});

export const openTime = (seconds: number, interval: Interval) =>
  Math.floor(seconds / INTERVAL_SECONDS[interval]) * INTERVAL_SECONDS[interval];

/** Pages of candles, newest page first, as one list with the oldest candle first. */
export function joinPages(pages: readonly Candle[][]): Bar[] {
  const bars = new Map<number, Bar>();
  for (const page of pages.toReversed()) {
    for (const candle of page) {
      const bar = toBar(candle);
      bars.set(bar.time, bar);
    }
  }
  return [...bars.values()].sort((a, b) => a.time - b.time);
}

/** Many small candles as one. */
export function mergeBars(time: number, bars: readonly Bar[]): Bar | null {
  if (bars.length === 0) return null;
  return {
    time,
    open: bars[0].open,
    high: Math.max(...bars.map(({ high }) => high)),
    low: Math.min(...bars.map(({ low }) => low)),
    close: bars[bars.length - 1].close,
    volume: bars.reduce((sum, { volume }) => sum + volume, 0),
  };
}

/**
 * The candle that is still open. The exchange sends only finished ones, so this one is built from
 * live prices. It can miss a price between two updates; the finished candle corrects that.
 */
export function addPrice(current: Bar | null, time: number, price: number): Bar {
  if (current && current.time > time) return current;
  if (!current || current.time < time) {
    return { time, open: price, high: price, low: price, close: price, volume: 0 };
  }
  return {
    ...current,
    high: Math.max(current.high, price),
    low: Math.min(current.low, price),
    close: price,
  };
}
