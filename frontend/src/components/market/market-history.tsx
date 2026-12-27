"use client";

import { useQuery } from "@tanstack/react-query";
import dynamic from "next/dynamic";
import { useMemo, useState } from "react";
import { Empty, Panel } from "@/components/bits";
import type { Line } from "@/components/chart/line-chart";
import { Choice } from "@/components/choice";
import { fearGreedQuery, fundingQuery, metricsQuery } from "@/lib/api/queries";
import { formatNumber, formatPercent } from "@/lib/format";
import { SERIES } from "@/lib/theme";

const LineChart = dynamic(() => import("@/components/chart/line-chart"), { ssr: false });

const RANGES = [
  { value: "288", label: "24 hours" },
  { value: "864", label: "3 days" },
] as const;

const asCoins = (value: number) => formatNumber(String(value), { digits: 0 });
const asRatio = (value: number) => formatNumber(String(value));
const asRate = (value: number) => formatPercent(String(value), { digits: 4, signed: true });
const asWhole = (value: number) => String(Math.round(value));

type Row = Record<string, unknown>;

function toPoints<T extends Row>(rows: readonly T[] | undefined, time: keyof T, value: keyof T) {
  return (rows ?? [])
    .filter((row) => row[value] !== null)
    .map((row) => ({ time: Date.parse(row[time] as string) / 1000, value: Number(row[value]) }));
}

export function MarketHistory() {
  const [range, setRange] = useState<(typeof RANGES)[number]["value"]>("288");
  const { data: metrics } = useQuery(metricsQuery(Number(range)));
  const { data: funding } = useQuery(fundingQuery);
  const { data: moods } = useQuery(fearGreedQuery);

  const interest = useMemo<Line[]>(
    () => [
      {
        id: "open_interest",
        label: "BTC",
        color: SERIES[0],
        points: toPoints(metrics, "time", "open_interest"),
      },
    ],
    [metrics],
  );
  const ratios = useMemo<Line[]>(
    () =>
      (
        [
          ["all_account_ratio", "All accounts"],
          ["top_account_ratio", "Top traders, by account"],
          ["top_position_ratio", "Top traders, by position size"],
        ] as const
      ).map(([id, label], index) => ({
        id,
        label,
        color: SERIES[index],
        points: toPoints(metrics, "time", id),
      })),
    [metrics],
  );
  const taker = useMemo<Line[]>(
    () => [
      {
        id: "taker",
        label: "Bought per sold",
        color: SERIES[0],
        points: toPoints(metrics, "time", "taker_volume_ratio"),
      },
    ],
    [metrics],
  );
  const rates = useMemo<Line[]>(
    () => [
      {
        id: "rate",
        label: "Rate",
        color: SERIES[0],
        points: toPoints(funding, "funding_time", "rate"),
      },
    ],
    [funding],
  );
  const mood = useMemo<Line[]>(
    () => [
      { id: "mood", label: "Index", color: SERIES[0], points: toPoints(moods, "date", "value") },
    ],
    [moods],
  );

  return (
    <>
      <div className="bg-card flex items-center justify-between px-3 pt-3">
        <h2 className="text-base">Positions in the market</h2>
        <Choice label="Time range" options={RANGES} value={range} onChange={setRange} />
      </div>
      <div className="grid gap-px md:grid-cols-3">
        <Small title="Open interest" lines={interest} format={asCoins} />
        <Small title="Longs per short" lines={ratios} format={asRatio} />
        <Small title="Market orders, buys per sell" lines={taker} format={asRatio} />
      </div>
      <div className="bg-card px-3 pt-3">
        <h2 className="text-base">Longer trends</h2>
      </div>
      <div className="grid gap-px md:grid-cols-2">
        <Small title="Funding rate, last 90 payments" lines={rates} format={asRate} />
        <Small title="Fear & Greed, last 90 days" lines={mood} format={asWhole} />
      </div>
    </>
  );
}

function Small({
  title,
  lines,
  format,
}: {
  title: string;
  lines: Line[];
  format: (value: number) => string;
}) {
  const isEmpty = lines.every(({ points }) => points.length === 0);
  return (
    <Panel title={title}>
      <div className="h-44 pb-1">
        {isEmpty ? (
          <Empty>No data yet</Empty>
        ) : (
          <LineChart lines={lines} format={format} description={title} />
        )}
      </div>
    </Panel>
  );
}
