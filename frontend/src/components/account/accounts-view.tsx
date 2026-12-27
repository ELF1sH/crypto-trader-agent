"use client";

import { useQueries } from "@tanstack/react-query";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useMemo, useState } from "react";
import { AccountName, Change, Empty, Notice, Panel } from "@/components/bits";
import type { Line } from "@/components/chart/line-chart";
import { Choice } from "@/components/choice";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useAccounts, usePersonalAccount } from "@/lib/accounts";
import { errorText } from "@/lib/api/client";
import {
  countedSince,
  equityQuery,
  equityStep,
  RANGES,
  statisticsQuery,
  type Range,
} from "@/lib/api/queries";
import type { Account, Equity, Statistics } from "@/lib/api/types";
import { Decimal } from "@/lib/decimal";
import { formatDay, formatMoney, formatPercent } from "@/lib/format";
import { SERIES } from "@/lib/theme";
import { useNow } from "@/lib/use-now";
import { CreateAccount } from "./create-account";

const LineChart = dynamic(() => import("@/components/chart/line-chart"), { ssr: false });

export const RANGE_OPTIONS: readonly { value: Range; label: string }[] = [
  { value: "24h", label: "24 hours" },
  { value: "7d", label: "7 days" },
  { value: "30d", label: "30 days" },
  { value: "all", label: "All" },
];
const asReturn = (value: number) => formatPercent(String(value), { signed: true });
const NONE: Account[] = [];

/** Every account next to the others. */
export function AccountsView() {
  const { accounts, error, colorOf } = useAccounts();
  const [showsClosed, setShowsClosed] = useState(false);
  const open = useMemo(
    () => accounts?.filter(({ status }) => status === "active") ?? NONE,
    [accounts],
  );
  const closed = (accounts?.length ?? 0) - open.length;
  const listed = showsClosed ? (accounts ?? NONE) : open;

  return (
    <div className="grid gap-px">
      <div className="bg-card flex flex-wrap items-center justify-between gap-3 px-4 py-3">
        <h1 className="text-xl">Accounts</h1>
        <CreateAccount />
      </div>
      {error && !accounts && <Notice tone="loss">{errorText(error)}</Notice>}
      {accounts && open.length > 0 && <ReturnChart accounts={open} colorOf={colorOf} />}
      <Panel
        title="Side by side"
        actions={
          closed > 0 && (
            <label className="flex items-center gap-2 text-sm">
              <Checkbox checked={showsClosed} onCheckedChange={(isOn) => setShowsClosed(isOn)} />
              Show {closed} closed
            </label>
          )
        }
      >
        {listed.length > 0 ? (
          <Comparison accounts={listed} colorOf={colorOf} />
        ) : (
          <Empty>
            {accounts
              ? "No accounts yet. Create one for yourself and one for each agent."
              : "Loading accounts"}
          </Empty>
        )}
      </Panel>
    </div>
  );
}

function Comparison({
  accounts,
  colorOf,
}: {
  accounts: readonly Account[];
  colorOf: (id: string) => string;
}) {
  const { personalId } = usePersonalAccount();
  const statistics = useQueries({
    queries: accounts.map(({ id }) => statisticsQuery(id)),
    combine: (all) => new Map(all.map(({ data }, index) => [accounts[index].id, data])),
  });
  const rows = accounts.toSorted((a, b) => new Decimal(b.total_return).cmp(a.total_return));
  const right = "text-right";
  return (
    <Table className="narrow">
      <TableHeader>
        <TableRow>
          <TableHead>Account, best return first</TableHead>
          <TableHead className={right}>Return</TableHead>
          <TableHead className={right}>Equity</TableHead>
          <TableHead className={right}>Started with</TableHead>
          <TableHead className={right}>Largest drop</TableHead>
          <TableHead className={right}>Finished positions</TableHead>
          <TableHead className={right}>Win rate</TableHead>
          <TableHead className={right}>Profit before costs</TableHead>
          <TableHead className={right}>Fees</TableHead>
          <TableHead className={right}>Funding</TableHead>
          <TableHead className={right}>Leverage</TableHead>
          <TableHead>Counted since</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((account) => (
          <TableRow key={account.id}>
            <TableCell>
              <Link
                href={`/accounts/${account.id}`}
                className="inline-flex max-w-64 items-center gap-2 font-medium hover:underline"
              >
                <AccountName name={account.name} color={colorOf(account.id)} />
              </Link>
              {account.id === personalId && (
                <span className="text-muted-foreground ml-2">Yours</span>
              )}
              {account.status === "closed" && (
                <span className="text-muted-foreground ml-2">Closed</span>
              )}
            </TableCell>
            <TableCell className={right}>
              <Change value={account.total_return} as="percent" />
            </TableCell>
            <TableCell className={right}>{formatMoney(account.equity)}</TableCell>
            <TableCell className={right}>{formatMoney(account.starting_balance)}</TableCell>
            <ResultCells result={statistics.get(account.id)} />
            <TableCell className={right}>{account.leverage}x</TableCell>
            <TableCell>{formatDay(countedSince(account))}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function ResultCells({ result }: { result: Statistics | undefined }) {
  const right = "text-right";
  if (!result) {
    return Array.from({ length: 6 }, (_, index) => (
      <TableCell key={index} className={right}>
        –
      </TableCell>
    ));
  }
  return (
    <>
      <TableCell className={right}>{formatPercent(result.largest_drop)}</TableCell>
      <TableCell className={right}>{result.finished_positions}</TableCell>
      <TableCell className={right}>
        {result.win_rate === null ? "–" : formatPercent(result.win_rate, { digits: 0 })}
      </TableCell>
      <TableCell className={right}>
        <Change value={result.realized_pnl} />
      </TableCell>
      <TableCell className={right}>{formatMoney(result.fees)}</TableCell>
      <TableCell className={right}>
        <Change value={result.funding} />
      </TableCell>
    </>
  );
}

function ReturnChart({
  accounts,
  colorOf,
}: {
  accounts: readonly Account[];
  colorOf: (id: string) => string;
}) {
  const [range, setRange] = useState<Range>("7d");
  const [hidden, setHidden] = useState<ReadonlySet<string>>(new Set());
  const now = useNow(60_000);
  // More lines than there are colors could not be told apart.
  const shown = useMemo(
    () =>
      accounts
        .toSorted((a, b) => a.created_at.localeCompare(b.created_at))
        .filter(({ id }) => !hidden.has(id))
        .slice(0, SERIES.length),
    [accounts, hidden],
  );
  // One step for all, so the lines can be compared point by point.
  const oldest = Math.min(...shown.map((account) => Date.parse(countedSince(account))));
  const span = Math.min(((now ?? oldest) - oldest) / 1000, RANGES[range]);
  const step = shown.length > 0 ? equityStep(span) : "5m";
  const histories = useQueries({
    queries: shown.map((account) => ({
      ...equityQuery(account, range, step),
      enabled: now !== null,
    })),
    combine: onlyData,
  });
  const names = shown.map(({ id, name }) => `${id}:${name}:${colorOf(id)}`).join();
  const lines = useMemo<Line[]>(
    () =>
      shown.map((account, index) => ({
        id: account.id,
        label: account.name,
        color: colorOf(account.id),
        points: (histories[index] ?? []).map(({ time, equity }) => ({
          time: Date.parse(time) / 1000,
          value: Number(equity) / Number(account.starting_balance) - 1,
        })),
      })),
    // The list is read again every few seconds, but the chart changes only with these.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [names, histories],
  );
  const isEmpty = lines.every(({ points }) => points.length === 0);

  return (
    <Panel
      title="Return over time"
      actions={
        <Choice label="Time range" options={RANGE_OPTIONS} value={range} onChange={setRange} />
      }
    >
      {accounts.length > 1 && (
        <fieldset className="flex flex-wrap gap-x-4 gap-y-1 px-3 pt-1 pb-2 text-sm">
          <legend className="sr-only">Accounts in the chart</legend>
          {accounts.map(({ id, name }) => (
            <label key={id} className="flex items-center gap-2">
              <Checkbox
                checked={shown.some((account) => account.id === id)}
                onCheckedChange={(isOn) =>
                  setHidden((old) => {
                    const next = new Set(old);
                    if (isOn) next.delete(id);
                    else next.add(id);
                    return next;
                  })
                }
              />
              <AccountName name={name} color={colorOf(id)} />
            </label>
          ))}
        </fieldset>
      )}
      {accounts.length - hidden.size > SERIES.length && (
        <p className="text-muted-foreground px-3 pb-2 text-xs">
          The chart shows {SERIES.length} accounts at most. Turn some off to see others.
        </p>
      )}
      <div className="h-72 pb-1">
        {isEmpty ? (
          <Empty>The first point appears within 5 minutes after an account is created.</Empty>
        ) : (
          <LineChart
            lines={lines}
            format={asReturn}
            description="Return of each account over time"
          />
        )}
      </div>
    </Panel>
  );
}

const onlyData = (results: { data?: Equity[] }[]) => results.map(({ data }) => data);
