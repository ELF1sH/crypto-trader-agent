import { SERIES } from "@/lib/theme";

export interface Indicator {
  /** The exchange's name for it. */
  name: string;
  label: string;
  /** Drawn over the candles, or in a pane of its own. */
  place: "price" | "own";
  color: string;
}

/** Each indicator keeps its color, whichever others are shown. */
export const INDICATORS: readonly Indicator[] = [
  { name: "ema_20", label: "EMA 20", place: "price", color: SERIES[0] },
  { name: "ema_50", label: "EMA 50", place: "price", color: SERIES[1] },
  { name: "ema_200", label: "EMA 200", place: "price", color: SERIES[2] },
  { name: "sma_20", label: "SMA 20", place: "price", color: SERIES[3] },
  { name: "sma_50", label: "SMA 50", place: "price", color: SERIES[4] },
  { name: "sma_200", label: "SMA 200", place: "price", color: SERIES[5] },
  { name: "rsi_14", label: "RSI 14", place: "own", color: SERIES[0] },
  { name: "macd_12_26_9", label: "MACD 12, 26, 9", place: "own", color: SERIES[0] },
  { name: "atr_14", label: "ATR 14", place: "own", color: SERIES[2] },
];

export const findIndicators = (names: readonly string[]) =>
  INDICATORS.filter(({ name }) => names.includes(name));
