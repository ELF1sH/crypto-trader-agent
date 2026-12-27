"use client";

import { useQuery } from "@tanstack/react-query";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useMemo, useState } from "react";
import { Change, Empty, Panel, Stat } from "@/components/bits";
import type { Line } from "@/components/chart/line-chart";
import { Choice } from "@/components/choice";
import { buttonVariants } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useAccounts } from "@/lib/accounts";
import { countedSince, equityQuery, statisticsQuery, type Range } from "@/lib/api/queries";
import type { Account } from "@/lib/api/types";
import { formatDay, formatMoney, formatPercent } from "@/lib/format";
import { useAccount } from "@/lib/live/hooks";
import { NO_SERIES } from "@/lib/theme";
import { AccountBar } from "./account-bar";
import { AccountSettings } from "./account-settings";
import { RANGE_OPTIONS } from "./accounts-view";
import { LedgerHistory, OrderHistory, PositionHistory, TradeHistory } from "./history-tables";
import { MissingAccount } from "./missing-account";
import { OpenPositions, WaitingOrders } from "./open-tables";

import { useAccountNews } from "./use-account-news";

const LineChart = dynamic(() => import("@/components/chart/line-chart"), { ssr: false });

const TABS = [
  { value: "now", label: "Open now" },
  { value: "positions", label: "Positions" },
  { value: "orders", label: "Orders" },
  { value: "trades", label: "Trades" },
  { value: "ledger", label: "Balance changes" },
  { value: "settings", label: "Settings" },
] as const;

export function AccountView({ accountId, tab }: { accountId: string; tab: string | undefined }) {
  const { account, positions, orders } = useAccount(accountId);
  useAccountNews(accountId);
  const first = TABS.find(({ value }) => value === tab)?.value ?? "now";
  if (!account.data) return <MissingAccount error={account.error} />;
  return (
    <div className="grid gap-px">
      <h1 className="sr-only">{account.data.name}</h1>
      <AccountBar
        account={account.data}
        positions={positions}
        base="/accounts"
        actions={
          account.data.status === "active" && (
            <Link href={`/trade/${accountId}`} className={buttonVariants()}>
              Trade
            </Link>
          )
        }
      />
      <Results account={account.data} />
      <Tabs
        defaultValue={first}
        // In the address, so that a reload or a link opens the same tab.
        onValueChange={(value) => window.history.replaceState(null, "", `?tab=${value}`)}
        className="bg-card gap-0"
      >
        <TabsList variant="line" className="h-10! w-full justify-start overflow-x-auto px-2">
          {TABS.map(({ value, label }) => (
            <TabsTrigger key={value} value={value} className="flex-none px-2.5">
              {label}
            </TabsTrigger>
          ))}
        </TabsList>
        <TabsContent value="now">
          <OpenPositions account={account.data} positions={positions} />
          <WaitingOrders account={account.data} orders={orders} />
        </TabsContent>
        <TabsContent value="positions">
          <PositionHistory accountId={accountId} />
        </TabsContent>
        <TabsContent value="orders">
          <OrderHistory accountId={accountId} />
        </TabsContent>
        <TabsContent value="trades">
          <TradeHistory accountId={accountId} />
        </TabsContent>
        <TabsContent value="ledger">
          <LedgerHistory accountId={accountId} />
        </TabsContent>
        <TabsContent value="settings">
          <AccountSettings
            account={account.data}
            isEmpty={positions?.length === 0 && orders?.length === 0}
          />
        </TabsContent>
      </Tabs>
    </div>
  );
}

const asMoney = (value: number) => formatMoney(String(value));

function Results({ account }: { account: Account }) {
  const { colorOf } = useAccounts();
  const [range, setRange] = useState<Range>("7d");
  const { data: result } = useQuery(statisticsQuery(account.id));
  const { data: history } = useQuery(equityQuery(account, range));
  const color = colorOf(account.id);
  const lines = useMemo<Line[]>(() => {
    const line = (id: "equity" | "balance", label: string, lineColor: string): Line => ({
      id,
      label,
      color: lineColor,
      points: (history ?? []).map((row) => ({
        time: Date.parse(row.time) / 1000,
        value: Number(row[id]),
      })),
    });
    return [line("balance", "Balance", NO_SERIES), line("equity", "Equity", color)];
  }, [history, color]);

  return (
    <div className="grid gap-px lg:grid-cols-[1fr_22rem]">
      <Panel
        title="Balance and equity over time"
        actions={
          <Choice label="Time range" options={RANGE_OPTIONS} value={range} onChange={setRange} />
        }
      >
        <div className="h-64 pb-1">
          {history?.length ? (
            <LineChart
              lines={lines}
              format={asMoney}
              description={`Balance and equity of ${account.name} over time`}
            />
          ) : (
            <Empty>
              {history ? "The first point appears within 5 minutes." : "Loading the history"}
            </Empty>
          )}
        </div>
      </Panel>
      <Panel title={`Results since ${formatDay(countedSince(account))}`}>
        <dl className="grid grid-cols-2 gap-x-6 gap-y-4 px-3 py-3">
          <Stat label="Profit before costs">
            {result ? <Change value={result.realized_pnl} /> : "–"}
          </Stat>
          <Stat label="Largest drop">{result ? formatPercent(result.largest_drop) : "–"}</Stat>
          <Stat label="Fees paid">{result ? formatMoney(result.fees) : "–"}</Stat>
          <Stat label="Funding">{result ? <Change value={result.funding} /> : "–"}</Stat>
          <Stat label="Finished positions">{result?.finished_positions ?? "–"}</Stat>
          <Stat label="Win rate">
            {result?.win_rate ? formatPercent(result.win_rate, { digits: 0 }) : "–"}
          </Stat>
          <Stat label="Started with">{formatMoney(account.starting_balance)}</Stat>
          <Stat label="Leverage">{account.leverage}x</Stat>
        </dl>
      </Panel>
    </div>
  );
}
