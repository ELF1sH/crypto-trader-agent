"use client";

import { Empty, Panel } from "@/components/bits";
import { Decimal } from "@/lib/decimal";
import { formatNumber, formatPrice } from "@/lib/format";
import { useOrderBook } from "@/lib/live/hooks";
import { cn } from "cn";

interface Props {
  rows: number;
  /** Lets a price be picked for an order. */
  onPick?: (price: string) => void;
  className?: string;
}

export function OrderBook({ rows, onPick, className }: Props) {
  const book = useOrderBook();
  if (!book || !book.bids.length || !book.asks.length) {
    return (
      <Panel title="Order book" className={className}>
        <Empty>No order book yet</Empty>
      </Panel>
    );
  }
  const asks = addTotals(book.asks.slice(0, rows));
  const bids = addTotals(book.bids.slice(0, rows));
  const deepest = Decimal.max(asks.at(-1)!.total, bids.at(-1)!.total);
  const spread = new Decimal(book.asks[0][0]).sub(book.bids[0][0]);
  return (
    <Panel title="Order book" className={className}>
      <div className="narrow px-3 pt-1 pb-2 text-xs">
        <div className="text-muted-foreground grid grid-cols-3 pb-1">
          <span>Price</span>
          <span className="text-right">BTC</span>
          <span className="text-right">Total</span>
        </div>
        {asks.toReversed().map((level) => (
          <Level
            key={level.price}
            {...level}
            side="ask"
            share={level.total.div(deepest).toNumber()}
            onPick={onPick}
          />
        ))}
        <div className="text-muted-foreground flex justify-between py-1.5">
          <span>Spread</span>
          <span>{formatNumber(spread, { digits: 1 })}</span>
        </div>
        {bids.map((level) => (
          <Level
            key={level.price}
            {...level}
            side="bid"
            share={level.total.div(deepest).toNumber()}
            onPick={onPick}
          />
        ))}
      </div>
    </Panel>
  );
}

function addTotals(levels: readonly string[][]) {
  let total = new Decimal(0);
  return levels.map(([price, quantity]) => {
    total = total.add(quantity);
    return { price, quantity, total };
  });
}

function Level({
  price,
  quantity,
  total,
  side,
  share,
  onPick,
}: {
  price: string;
  quantity: string;
  total: Decimal;
  side: "ask" | "bid";
  share: number;
  onPick?: (price: string) => void;
}) {
  const isAsk = side === "ask";
  const cells = (
    <>
      <span
        className={cn("absolute inset-y-0 right-0", isAsk ? "bg-loss/15" : "bg-gain/15")}
        style={{ width: `${share * 100}%` }}
      />
      <span className={cn("relative text-left", isAsk ? "text-loss-text" : "text-gain-text")}>
        {formatPrice(price)}
      </span>
      <span className="relative text-right">{formatNumber(quantity, { digits: 3 })}</span>
      <span className="text-muted-foreground relative text-right">
        {formatNumber(total, { digits: 3 })}
      </span>
    </>
  );
  const row = "relative grid w-full grid-cols-3 py-px leading-5";
  if (!onPick) return <div className={row}>{cells}</div>;
  return (
    <button
      type="button"
      className={cn(row, "hover:bg-accent")}
      title="Use this price in the order"
      onClick={() => onPick(price)}
    >
      {cells}
    </button>
  );
}
