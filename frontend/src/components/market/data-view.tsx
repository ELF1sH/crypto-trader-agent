"use client";

import { useQuery } from "@tanstack/react-query";
import { Empty, Notice, Panel, Stat } from "@/components/bits";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { errorText } from "@/lib/api/client";
import { dataHealthQuery } from "@/lib/api/queries";
import { formatBytes, formatDateTime, formatDuration } from "@/lib/format";
import { useExchangeStatus, useTicker, type ExchangeStatus } from "@/lib/live/hooks";
import { useNow } from "@/lib/use-now";

const HOUR = 3_600;
/** How old the newest row may get, a little above how often a new one arrives. */
const KINDS: Record<string, { label: string; every: string; oldest: number }> = {
  candles_1m: { label: "Candles", every: "Every minute", oldest: 180 },
  mark_candles_1m: { label: "Mark price candles", every: "Every minute", oldest: 240 },
  order_book_snapshots: { label: "Order book snapshots", every: "Every 10 seconds", oldest: 60 },
  market_metrics_5m: {
    label: "Open interest and ratios",
    every: "Every 5 minutes",
    oldest: 20 * 60,
  },
  funding_rates: { label: "Funding rates", every: "Every 8 hours", oldest: 8.5 * HOUR },
  fear_greed: { label: "Fear & Greed", every: "Once a day", oldest: 49 * HOUR },
};

const EXPLANATIONS: Record<ExchangeStatus, string> = {
  connecting: "Waiting for the exchange.",
  live: "Prices are arriving, and orders are accepted.",
  stale:
    "No price has arrived for more than 10 seconds. New orders are refused until prices come back. Positions and waiting orders are safe: missed prices are checked afterwards.",
  recovering:
    "The engine is going through the prices it missed, and fills the orders they reached. New orders are accepted again once it has finished.",
  offline:
    "This page cannot reach the exchange, so what it shows is out of date. It keeps trying to connect.",
};

export function DataView() {
  const { data: health, error } = useQuery(dataHealthQuery);
  const status = useExchangeStatus();
  const ticker = useTicker();
  const now = useNow();
  const age = ticker && now !== null ? (now - Date.parse(ticker.time)) / 1000 : null;

  return (
    <div className="grid gap-px">
      <div className="bg-card px-4 py-3">
        <h1 className="text-xl">Data health</h1>
        <p className="text-muted-foreground mt-1 max-w-prose">{EXPLANATIONS[status]}</p>
      </div>
      {error && <Notice tone="loss">{errorText(error)}</Notice>}
      <dl className="bg-card grid grid-cols-3 gap-6 px-4 py-3">
        <Stat label="Last price arrived">
          {age === null ? "–" : age < 3 ? "Just now" : `${formatDuration(age)} ago`}
        </Stat>
        <Stat label="Database">{health ? formatBytes(health.database_bytes) : "–"}</Stat>
        <Stat label="Free disk space">{health ? formatBytes(health.free_disk_bytes) : "–"}</Stat>
      </dl>
      <Panel title="Stored data">
        {!health ? (
          <Empty>Loading</Empty>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Data</TableHead>
                <TableHead>Collected</TableHead>
                <TableHead>Newest</TableHead>
                <TableHead>Age</TableHead>
                <TableHead>Missing in the last 24 hours</TableHead>
                <TableHead>State</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {health.data.map(({ name, newest, age_seconds, missing_last_day }) => {
                const kind = KINDS[name];
                const isLate = age_seconds === null || (kind && age_seconds > kind.oldest);
                const state = isLate ? "Late" : missing_last_day ? "Has gaps" : "Up to date";
                return (
                  <TableRow key={name}>
                    <TableCell className="font-medium">{kind?.label ?? name}</TableCell>
                    <TableCell>{kind?.every ?? "–"}</TableCell>
                    <TableCell>{newest ? formatDateTime(newest) : "Nothing yet"}</TableCell>
                    <TableCell>
                      {age_seconds === null ? "–" : formatDuration(age_seconds)}
                    </TableCell>
                    <TableCell>{missing_last_day ?? "Not checked"}</TableCell>
                    <TableCell>
                      <span className="inline-flex items-center gap-2">
                        <span
                          className={`size-2 rounded-full ${state === "Up to date" ? "bg-gain" : "bg-warn"}`}
                        />
                        {state}
                      </span>
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        )}
      </Panel>
    </div>
  );
}
