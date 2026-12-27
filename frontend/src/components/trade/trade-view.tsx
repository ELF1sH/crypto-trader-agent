"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { AccountBar } from "@/components/account/account-bar";
import { OpenPositions, WaitingOrders } from "@/components/account/open-tables";
import { MissingAccount } from "@/components/account/missing-account";
import { useAccountNews } from "@/components/account/use-account-news";
import { ChartPanel } from "@/components/chart/chart-panel";
import type { Level } from "@/components/chart/price-chart";
import { OrderBook } from "@/components/market/order-book";
import { buttonVariants } from "@/components/ui/button";
import { useAccounts } from "@/lib/accounts";
import type { Order, Position } from "@/lib/api/types";
import { Decimal } from "@/lib/decimal";
import { formatQuantity } from "@/lib/format";
import { useAccount } from "@/lib/live/hooks";
import { needsPrice, type Draft } from "@/lib/trading/ticket";
import { ORDER_TYPES } from "@/lib/words";
import { EMPTY_DRAFT, OrderTicket } from "./order-ticket";

export function TradeView({ accountId }: { accountId: string }) {
  const { account, positions, orders } = useAccount(accountId);
  useAccountNews(accountId);
  const { colorOf } = useAccounts();
  const [draft, setDraft] = useState<Draft>(EMPTY_DRAFT);
  const levels = useMemo(() => toLevels(positions ?? [], orders ?? []), [positions, orders]);
  const change = (next: Partial<Draft>) => setDraft((old) => ({ ...old, ...next }));

  if (!account.data) return <MissingAccount error={account.error} />;
  return (
    <div className="grid gap-px">
      <h1 className="sr-only">Trade on {account.data.name}</h1>
      <AccountBar
        account={account.data}
        positions={positions}
        base="/trade"
        actions={
          <Link
            href={`/accounts/${accountId}`}
            className={buttonVariants({ variant: "secondary" })}
          >
            Results and settings
          </Link>
        }
      />
      <div className="grid gap-px lg:grid-cols-[1fr_20rem] xl:grid-cols-[1fr_15rem_20rem]">
        <ChartPanel levels={levels} className="h-[55vh] min-h-96 xl:h-auto" />
        <OrderBook
          rows={12}
          className="order-last lg:col-span-2 xl:order-none xl:col-span-1"
          onPick={(price) => change({ price, type: needsPrice(draft.type) ? draft.type : "limit" })}
        />
        <OrderTicket
          account={account.data}
          positions={positions ?? []}
          color={colorOf(accountId)}
          draft={draft}
          onChange={change}
        />
      </div>
      <OpenPositions account={account.data} positions={positions} />
      <WaitingOrders account={account.data} orders={orders} />
    </div>
  );
}

function toLevels(positions: readonly Position[], orders: readonly Order[]): Level[] {
  return [
    ...positions.flatMap((position): Level[] => {
      const tone = position.side === "long" ? "gain" : "loss";
      const quantity = formatQuantity(position.quantity);
      const entry: Level = {
        id: `${position.id}-entry`,
        price: position.entry_price,
        label: `${position.side === "long" ? "Long" : "Short"} ${quantity}`,
        tone,
      };
      if (new Decimal(position.liquidation_price).isZero()) return [entry];
      const label = `${position.side === "long" ? "Long" : "Short"} liquidation`;
      return [
        entry,
        { id: `${position.id}-end`, price: position.liquidation_price, label, tone: "warn" },
      ];
    }),
    ...orders.flatMap((order): Level[] => {
      const price = order.limit_price ?? order.trigger_price;
      if (!price) return [];
      const label = `${ORDER_TYPES[order.type]} ${formatQuantity(order.quantity)}`;
      return [{ id: order.id, price, label, tone: "plain" }];
    }),
  ];
}
