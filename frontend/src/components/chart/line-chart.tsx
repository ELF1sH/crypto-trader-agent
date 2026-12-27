"use client";

import {
  createChart,
  LineSeries,
  type IChartApi,
  type ISeriesApi,
  type UTCTimestamp,
} from "lightweight-charts";
import { useEffect, useRef, useState } from "react";
import { formatDateTime } from "@/lib/format";
import { chartOptions } from "./chart-options";

export interface Line {
  id: string;
  label: string;
  color: string;
  points: readonly { time: number; value: number }[];
}

interface Props {
  lines: readonly Line[];
  /** Must stay the same function between renders. */
  format: (value: number) => string;
  /** Read by screen readers in place of the drawing. */
  description: string;
}

/** Lines over time on one scale. Hovering shows every line's value at that moment. */
export default function LineChart({ lines, format, description }: Props) {
  const container = useRef<HTMLDivElement>(null);
  const [chart, setChart] = useState<IChartApi | null>(null);
  const [hoveredTime, setHoveredTime] = useState<number | null>(null);

  useEffect(() => {
    const api = createChart(container.current!, {
      ...chartOptions,
      rightPriceScale: { borderVisible: false, scaleMargins: { top: 0.12, bottom: 0.08 } },
      timeScale: {
        ...chartOptions.timeScale,
        rightOffset: 0,
        fixLeftEdge: true,
        fixRightEdge: true,
      },
      handleScroll: { mouseWheel: false },
      handleScale: { mouseWheel: false },
    });
    api.subscribeCrosshairMove(({ time }) => setHoveredTime(time ? Number(time) : null));

    setChart(api);
    return () => {
      setChart(null);
      api.remove();
    };
  }, []);

  const drawn = useRef(new Map<string, ISeriesApi<"Line">>());
  useEffect(() => {
    if (!chart) return;
    const current = drawn.current;
    return () => current.clear();
  }, [chart]);
  useEffect(() => {
    if (!chart) return;
    for (const [id, series] of drawn.current) {
      if (lines.some((line) => line.id === id)) continue;
      chart.removeSeries(series);
      drawn.current.delete(id);
    }
    for (const { id, color, points } of lines) {
      let series = drawn.current.get(id);
      if (!series) {
        series = chart.addSeries(LineSeries, { lineWidth: 2, priceLineVisible: false });
        drawn.current.set(id, series);
      }
      series.applyOptions({
        color,
        priceFormat: { type: "custom", formatter: format, minMove: 0.0001 },
      });
      series.setData(points.map(({ time, value }) => ({ time: time as UTCTimestamp, value })));
    }
    chart.timeScale().fitContent();
  }, [chart, lines, format]);

  return (
    <figure className="flex h-full min-h-0 flex-col" aria-label={description}>
      <figcaption className="narrow flex min-h-5 flex-wrap gap-x-4 px-3 text-xs">
        {lines.map(({ id, label, color, points }) => {
          const point =
            hoveredTime === null
              ? points.at(-1)
              : points.findLast(({ time }) => time <= hoveredTime);
          return (
            <span key={id} className="inline-flex items-center gap-1.5">
              <span className="h-0.5 w-3" style={{ background: color }} />
              <span className="font-semibold">{point ? format(point.value) : "–"}</span>
              <span className="text-muted-foreground">{label}</span>
            </span>
          );
        })}
        {hoveredTime !== null && (
          <span className="text-muted-foreground">{formatDateTime(hoveredTime * 1000)}</span>
        )}
      </figcaption>
      <div ref={container} className="min-h-0 flex-1" aria-hidden />
    </figure>
  );
}
