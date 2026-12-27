"use client";

import {
  CandlestickSeries,
  createChart,
  HistogramSeries,
  LineSeries,
  LineStyle,
  type IChartApi,
  type ISeriesApi,
  type UTCTimestamp,
} from "lightweight-charts";
import { useEffect, useEffectEvent, useMemo, useRef, useState } from "react";
import { Notice } from "@/components/bits";
import { errorText } from "@/lib/api/client";
import type { Interval } from "@/lib/api/types";
import { formatCompact, formatDateTime, formatNumber, formatPrice } from "@/lib/format";
import { COLORS, SERIES } from "@/lib/theme";
import type { Bar } from "./candles";
import { chartOptions } from "./chart-options";
import { findIndicators, type Indicator } from "./indicators";
import { useBars, useIndicatorPoints, useOpenBar, type IndicatorPoints } from "./use-bars";

/** A level on the chart, such as an entry price or a waiting order. */
export interface Level {
  id: string;
  price: string;
  label: string;
  tone: "gain" | "loss" | "warn" | "plain";
}

interface Props {
  interval: Interval;
  indicators: readonly string[];
  levels?: readonly Level[];
}

type AnySeries = ISeriesApi<"Candlestick"> | ISeriesApi<"Line"> | ISeriesApi<"Histogram">;

const NO_LEVELS: readonly Level[] = [];
const PIXELS_PER_BAR = 8;
const at = (time: number) => time as UTCTimestamp;

export default function PriceChart({ interval, indicators, levels = NO_LEVELS }: Props) {
  const container = useRef<HTMLDivElement>(null);
  const [chart, setChart] = useState<{
    api: IChartApi;
    candles: ISeriesApi<"Candlestick">;
    volume: ISeriesApi<"Histogram">;
  } | null>(null);
  const [hoveredTime, setHoveredTime] = useState<number | null>(null);

  const { bars, error, isPending, hasNextPage, isFetchingNextPage, fetchNextPage } =
    useBars(interval);
  const openBar = useOpenBar(interval, bars);
  const shown = useMemo(() => findIndicators(indicators), [indicators]);
  const names = useMemo(() => shown.map(({ name }) => name), [shown]);
  const points = useIndicatorPoints(interval, names, bars);

  // --- Candles ------------------------------------------------------------------------------

  const drawnInterval = useRef<Interval | null>(null);
  const drawOpenBar = useEffectEvent(() => {
    if (chart && openBar && bars.length > 0) {
      chart.candles.update({ ...openBar, time: at(openBar.time) });
    }
  });
  useEffect(() => {
    if (!chart) return;
    chart.candles.setData(bars.map((bar) => ({ ...bar, time: at(bar.time) })));
    chart.volume.setData(bars.map(({ time, volume }) => ({ time: at(time), value: volume })));
    drawOpenBar();
    if (bars.length > 0 && drawnInterval.current !== interval) {
      drawnInterval.current = interval;
      chart.api.priceScale("right").applyOptions({ autoScale: true });
      chart.api.timeScale().setVisibleLogicalRange({
        from: bars.length - container.current!.clientWidth / PIXELS_PER_BAR,
        to: bars.length + 6,
      });
    }
  }, [chart, bars, interval]);
  useEffect(() => drawOpenBar(), [openBar]);

  const loadOlder = useEffectEvent((firstVisible: number) => {
    if (firstVisible < 100 && hasNextPage && !isFetchingNextPage) void fetchNextPage();
  });
  useEffect(() => {
    if (!chart) return;
    const scale = chart.api.timeScale();
    const onMove = (range: { from: number } | null) => range && loadOlder(range.from);
    scale.subscribeVisibleLogicalRangeChange(onMove);
    return () => scale.unsubscribeVisibleLogicalRangeChange(onMove);
  }, [chart]);

  // --- Indicators ---------------------------------------------------------------------------

  const lines = useRef<Map<string, AnySeries>>(new Map());
  const drawLines = useEffectEvent(() => {
    for (const [name, series] of lines.current) {
      const data = (points[name] ?? []).map(({ time, value }) => ({
        time: at(time),
        value,
        ...(name.endsWith("_histogram") && { color: value < 0 ? COLORS.loss : COLORS.gain }),
      }));
      (series as ISeriesApi<"Line">).setData(data);
    }
  });
  useEffect(() => {
    if (!chart) return;
    const current = lines.current;
    let pane = 1;
    for (const indicator of shown) {
      addIndicator(chart.api, indicator, indicator.place === "price" ? 0 : pane++, current);
    }
    chart.api.panes().forEach((one, index) => one.setStretchFactor(index === 0 ? 4 : 1));
    drawLines();
    return () => {
      // Panes of their own disappear with their last line.
      current.forEach((series) => chart.api.removeSeries(series));
      current.clear();
    };
  }, [chart, shown]);
  useEffect(() => drawLines(), [points]);

  // --- Levels -------------------------------------------------------------------------------

  useEffect(() => {
    if (!chart) return;
    const drawn = levels.map(({ price, label, tone }) =>
      chart.candles.createPriceLine({
        price: Number(price),
        title: label,
        color: tone === "plain" ? COLORS.ink : COLORS[tone],
        lineStyle: tone === "gain" || tone === "loss" ? LineStyle.Solid : LineStyle.Dashed,
        lineWidth: 1,
      }),
    );
    return () => drawn.forEach((line) => chart.candles.removePriceLine(line));
  }, [chart, levels]);

  // --- The chart itself ---------------------------------------------------------------------

  // Last, because effects are cleaned up in this order: everything else leaves the chart before
  // the chart itself is removed.
  useEffect(() => {
    const api = createChart(container.current!, chartOptions);
    const candles = api.addSeries(CandlestickSeries, {
      upColor: COLORS.gain,
      downColor: COLORS.loss,
      wickUpColor: COLORS.gain,
      wickDownColor: COLORS.loss,
      borderVisible: false,
      priceFormat: { type: "price", precision: 1, minMove: 0.1 },
    });
    const volume = api.addSeries(HistogramSeries, {
      priceScaleId: "volume",
      priceFormat: { type: "volume" },
      lastValueVisible: false,
      priceLineVisible: false,
      color: COLORS.axis,
    });
    volume.priceScale().applyOptions({ scaleMargins: { top: 0.86, bottom: 0 } });
    candles.priceScale().applyOptions({ scaleMargins: { top: 0.12, bottom: 0.18 } });
    api.subscribeCrosshairMove(({ time }) => setHoveredTime(time ? Number(time) : null));

    setChart({ api, candles, volume });
    return () => {
      setChart(null);
      api.remove();
    };
  }, []);

  const newest = openBar ?? bars.at(-1);
  const legendBar =
    hoveredTime === null || hoveredTime === newest?.time
      ? newest
      : bars.find(({ time }) => time === hoveredTime);

  return (
    <div className="relative h-full min-h-0">
      <div ref={container} className="absolute inset-0" />
      <Legend bar={legendBar} shown={shown} points={points} />
      {(isPending || error) && (
        <div className="absolute inset-0 grid place-items-center">
          {error ? (
            <Notice tone="loss">Candles could not be loaded. {errorText(error)}</Notice>
          ) : (
            <span className="text-muted-foreground">Loading candles</span>
          )}
        </div>
      )}
    </div>
  );
}

function addIndicator(
  chart: IChartApi,
  { name, color, place }: Indicator,
  pane: number,
  lines: Map<string, AnySeries>,
) {
  const common = { priceLineVisible: false, lastValueVisible: place === "own" };
  const line = (id: string, lineColor: string) => {
    const options = { ...common, color: lineColor, lineWidth: 2 as const };
    const series = chart.addSeries(LineSeries, options, pane);
    lines.set(id, series);
    return series;
  };
  if (name.startsWith("macd")) {
    lines.set(`${name}_histogram`, chart.addSeries(HistogramSeries, common, pane));
    line(name, color);
    line(`${name}_signal`, SERIES[1]);
    return;
  }
  const series = line(name, color);
  if (name.startsWith("rsi")) {
    for (const price of [30, 70]) {
      series.createPriceLine({
        price,
        color: COLORS.axis,
        lineWidth: 1,
        lineStyle: LineStyle.Dashed,
        axisLabelVisible: false,
      });
    }
  }
}

function Legend({
  bar,
  shown,
  points,
}: {
  bar: Bar | undefined;
  shown: readonly Indicator[];
  points: IndicatorPoints;
}) {
  if (!bar) return null;
  return (
    <div className="narrow pointer-events-none absolute top-2 right-16 left-3 z-10 text-xs">
      <div className="flex flex-wrap gap-x-3">
        <span className="text-muted-foreground">{formatDateTime(bar.time * 1000)}</span>
        {(["open", "high", "low", "close"] as const).map((name) => (
          <span key={name}>
            <span className="text-muted-foreground capitalize">{name}</span>{" "}
            {formatPrice(String(bar[name]))}
          </span>
        ))}
        {bar.volume > 0 && (
          <span>
            <span className="text-muted-foreground">Volume</span>{" "}
            {formatCompact(String(bar.volume))} BTC
          </span>
        )}
      </div>
      <div className="mt-1 flex flex-wrap gap-x-3">
        {shown.map(({ name, label, color }) => {
          const line = points[name];
          const point = line?.findLast(({ time }) => time <= bar.time);
          return (
            <span key={name} className="inline-flex items-center gap-1.5">
              <span className="h-0.5 w-3" style={{ background: color }} />
              <span className="text-muted-foreground">{label}</span>
              {point ? formatNumber(String(point.value), { digits: 1 }) : ""}
            </span>
          );
        })}
      </div>
    </div>
  );
}
