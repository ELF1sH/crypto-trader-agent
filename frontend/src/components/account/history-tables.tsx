"use client";

import {
  useInfiniteQuery,
  type InfiniteData,
  type UseInfiniteQueryResult,
} from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Change, Empty, Notice, Side } from "@/components/bits";
import { Button } from "@/components/ui/button";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { errorText } from "@/lib/api/client";
import { ledgerQuery, ordersQuery, positionsQuery, tradesQuery } from "@/lib/api/queries";
import type { LedgerEntry, Order, Position, Trade } from "@/lib/api/types";
import {
  formatDateTime,
  formatLeverage,
  formatMoney,
  formatPrice,
  formatQuantity,
} from "@/lib/format";
import { LEDGER_TYPES, LIQUIDITY, ORDER_STATUSES, ORDER_TYPES, REJECT_REASONS } from "@/lib/words";

interface Column<Row> {
  title: string;
  isNumber?: boolean;
  show: (row: Row) => ReactNode;
}

type Page<Row> = { items: Row[]; next_cursor?: string | null };

/** A list that grows at the bottom, newest rows first. */
function HistoryTable<Row extends { id: string | number }>({
  query,
  columns,
  empty,
}: {
  query: UseInfiniteQueryResult<InfiniteData<Page<Row>>>;
  columns: readonly Column<Row>[];
  empty: string;
}) {
  const rows = query.data?.pages.flatMap(({ items }) => items);
  if (!rows) {
    if (query.error) return <Notice tone="loss">{errorText(query.error)}</Notice>;
    return <Empty>Loading</Empty>;
  }
  if (rows.length === 0) return <Empty>{empty}</Empty>;
  const align = (column: Column<Row>) => (column.isNumber ? "text-right" : "");
  return (
    <>
      <Table className="narrow">
        <TableHeader>
          <TableRow>
            {columns.map((column) => (
              <TableHead key={column.title} className={align(column)}>
                {column.title}
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map((row) => (
            <TableRow key={row.id}>
              {columns.map((column) => (
                <TableCell key={column.title} className={align(column)}>
                  {column.show(row)}
                </TableCell>
              ))}
            </TableRow>
          ))}
        </TableBody>
      </Table>
      {query.hasNextPage && (
        <div className="p-3 text-center">
          <Button
            variant="secondary"
            size="sm"
            disabled={query.isFetchingNextPage}
            onClick={() => void query.fetchNextPage()}
          >
            Show older
          </Button>
        </div>
      )}
    </>
  );
}

const what = (row: Pick<Order, "action" | "position_side">) => (
  <>
    {row.action === "open" ? "Open" : "Close"} <Side side={row.position_side} />
  </>
);

const POSITION_STATUSES = { open: "Open", closed: "Closed", liquidated: "Liquidated" };
const POSITION_COLUMNS: Column<Position>[] = [
  { title: "Opened", show: (row) => formatDateTime(row.opened_at) },
  { title: "Closed", show: (row) => (row.closed_at ? formatDateTime(row.closed_at) : "–") },
  { title: "Side", show: (row) => <Side side={row.side} /> },
  { title: "Status", show: (row) => POSITION_STATUSES[row.status] },
  { title: "Entry price", isNumber: true, show: (row) => formatPrice(row.entry_price) },
  { title: "Still open, BTC", isNumber: true, show: (row) => formatQuantity(row.quantity) },
  { title: "Leverage", isNumber: true, show: (row) => formatLeverage(row.leverage) },
  {
    title: "Profit before fees and funding",
    isNumber: true,
    show: (row) => <Change value={row.realized_pnl} />,
  },
];

export function PositionHistory({ accountId }: { accountId: string }) {
  const query = useInfiniteQuery(positionsQuery(accountId));
  return <HistoryTable query={query} columns={POSITION_COLUMNS} empty="No positions yet" />;
}

const ORDER_COLUMNS: Column<Order>[] = [
  { title: "Placed", show: (row) => formatDateTime(row.created_at) },
  { title: "Order", show: (row) => ORDER_TYPES[row.type] },
  { title: "Side", show: what },
  {
    title: "Price",
    isNumber: true,
    show: (row) => {
      const price = row.limit_price ?? row.trigger_price;
      return price ? formatPrice(price) : "Market";
    },
  },
  {
    title: "Leverage",
    isNumber: true,
    show: (row) => (row.leverage ? `${row.leverage}x` : "–"),
  },
  { title: "Quantity, BTC", isNumber: true, show: (row) => formatQuantity(row.quantity) },
  { title: "Filled, BTC", isNumber: true, show: (row) => formatQuantity(row.filled_quantity) },
  {
    title: "Status",
    show: (row) => (
      <span title={row.reject_reason ? REJECT_REASONS[row.reject_reason] : undefined}>
        {ORDER_STATUSES[row.status]}
        {row.reject_reason && (
          <span className="text-muted-foreground block max-w-72 text-xs whitespace-normal">
            {REJECT_REASONS[row.reject_reason]}
          </span>
        )}
      </span>
    ),
  },
  { title: "Last change", show: (row) => formatDateTime(row.updated_at) },
];

export function OrderHistory({ accountId }: { accountId: string }) {
  const query = useInfiniteQuery(ordersQuery(accountId));
  return <HistoryTable query={query} columns={ORDER_COLUMNS} empty="No orders yet" />;
}

const TRADE_COLUMNS: Column<Trade>[] = [
  { title: "Time", show: (row) => formatDateTime(row.executed_at) },
  { title: "Order", show: (row) => ORDER_TYPES[row.order_type] },
  { title: "Side", show: what },
  { title: "Price", isNumber: true, show: (row) => formatPrice(row.price) },
  { title: "Quantity, BTC", isNumber: true, show: (row) => formatQuantity(row.quantity) },
  { title: "Fee", isNumber: true, show: (row) => formatMoney(row.fee) },
  {
    title: "Profit before the fee",
    isNumber: true,
    show: (row) => (row.action === "open" ? "–" : <Change value={row.realized_pnl} />),
  },
  { title: "Fee rate", show: (row) => LIQUIDITY[row.liquidity] },
  { title: "Filled", show: (row) => (row.is_recovered ? "Afterwards, from an outage" : "Live") },
];

export function TradeHistory({ accountId }: { accountId: string }) {
  const query = useInfiniteQuery(tradesQuery(accountId));
  return <HistoryTable query={query} columns={TRADE_COLUMNS} empty="No trades yet" />;
}

const LEDGER_COLUMNS: Column<LedgerEntry>[] = [
  { title: "Time", show: (row) => formatDateTime(row.created_at) },
  { title: "Reason", show: (row) => LEDGER_TYPES[row.type] },
  { title: "Amount", isNumber: true, show: (row) => <Change value={row.amount} /> },
  { title: "Balance after", isNumber: true, show: (row) => formatMoney(row.balance_after) },
];

export function LedgerHistory({ accountId }: { accountId: string }) {
  const query = useInfiniteQuery(ledgerQuery(accountId));
  return <HistoryTable query={query} columns={LEDGER_COLUMNS} empty="No balance changes yet" />;
}
