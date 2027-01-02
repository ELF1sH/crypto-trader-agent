"use client";

import { Change, Empty, Panel, Side } from "@/components/bits";
import { useConfirm } from "@/components/confirm";
import { useTradingGuard } from "@/components/trade/use-guard";
import { Button } from "@/components/ui/button";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { api, read } from "@/lib/api/client";
import type { Account, Order, Position } from "@/lib/api/types";
import { useChange } from "@/lib/api/use-change";
import { Decimal } from "@/lib/decimal";
import {
  formatDateTime,
  formatLeverage,
  formatMoney,
  formatPrice,
  formatQuantity,
} from "@/lib/format";
import { useExchangeStatus, useTicker } from "@/lib/live/hooks";
import { unrealizedPnl } from "@/lib/trading/formulas";
import { describeOrder, usePlaceOrder } from "@/lib/trading/use-place-order";
import { ORDER_STATUSES, ORDER_TYPES } from "@/lib/words";

const right = "text-right";

export function OpenPositions({
  account,
  positions,
}: {
  account: Account;
  positions: readonly Position[] | undefined;
}) {
  const mark = useTicker()?.mark_price;
  const isLive = useExchangeStatus() === "live";
  const confirm = useConfirm();
  const { place, isSending } = usePlaceOrder(account.id);

  const close = async (position: Position) => {
    const what = `${position.side} ${formatQuantity(position.quantity)} BTC`;
    const isSure = await confirm({
      title: `Close ${what} on ${account.name}?`,
      text: "The whole position closes at the market price. Its waiting orders are cancelled.",
      action: "Close position",
    });
    if (!isSure) return;
    await place({
      symbol: "BTCUSDT",
      position_side: position.side,
      action: "close",
      type: "market",
      quantity: position.quantity,
    });
  };

  return (
    <Panel title={`Open positions${positions?.length ? ` (${positions.length})` : ""}`}>
      {!positions?.length ? (
        <Empty>{positions ? "No open positions" : "Loading"}</Empty>
      ) : (
        <Table className="narrow">
          <TableHeader>
            <TableRow>
              <TableHead>Side</TableHead>
              <TableHead className={right}>Quantity, BTC</TableHead>
              <TableHead className={right}>Entry price</TableHead>
              <TableHead className={right}>Mark price</TableHead>
              <TableHead className={right}>Liquidation price</TableHead>
              <TableHead className={right}>Margin</TableHead>
              <TableHead className={right}>Unrealized profit</TableHead>
              <TableHead className={right}>On margin</TableHead>
              <TableHead>Opened</TableHead>
              <TableHead />
            </TableRow>
          </TableHeader>
          <TableBody>
            {positions.map((position) => {
              const profit = mark === undefined ? null : unrealizedPnl(position, mark);
              return (
                <TableRow key={position.id}>
                  <TableCell>
                    <Side side={position.side} /> {formatLeverage(position.leverage)}
                  </TableCell>
                  <TableCell className={right}>{formatQuantity(position.quantity)}</TableCell>
                  <TableCell className={right}>{formatPrice(position.entry_price)}</TableCell>
                  <TableCell className={right}>{mark ? formatPrice(mark) : "–"}</TableCell>
                  <TableCell className={right}>
                    {new Decimal(position.liquidation_price).isZero()
                      ? "None"
                      : formatPrice(position.liquidation_price)}
                  </TableCell>
                  <TableCell className={right}>{formatMoney(position.margin)}</TableCell>
                  <TableCell className={right}>
                    {profit ? <Change value={profit} /> : "–"}
                  </TableCell>
                  <TableCell className={right}>
                    {profit && !new Decimal(position.margin).isZero() ? (
                      <Change value={profit.div(position.margin)} as="percent" />
                    ) : (
                      "–"
                    )}
                  </TableCell>
                  <TableCell>{formatDateTime(position.opened_at)}</TableCell>
                  <TableCell className={right}>
                    <Button
                      variant="secondary"
                      size="xs"
                      disabled={!isLive || isSending}
                      onClick={() => void close(position)}
                    >
                      Close position
                    </Button>
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      )}
    </Panel>
  );
}

export function WaitingOrders({
  account,
  orders,
}: {
  account: Account;
  orders: readonly Order[] | undefined;
}) {
  const guard = useTradingGuard(account);
  const confirm = useConfirm();
  const cancelOne = useChange(
    account.id,
    (order: Order) =>
      read(
        api.DELETE("/api/v1/accounts/{account_id}/orders/{order_id}", {
          params: { path: { account_id: account.id, order_id: order.id } },
        }),
      ),
    "Order cancelled",
  );
  const cancelAll = useChange(
    account.id,
    () =>
      read(
        api.DELETE("/api/v1/accounts/{account_id}/orders", {
          params: { path: { account_id: account.id } },
        }),
      ),
    "All waiting orders cancelled",
  );

  return (
    <Panel
      title={`Waiting orders${orders?.length ? ` (${orders.length})` : ""}`}
      actions={
        orders !== undefined &&
        orders.length > 1 && (
          <Button
            variant="ghost"
            size="xs"
            disabled={cancelAll.isPending}
            onClick={async () => {
              const isSure = await confirm({
                title: `Cancel all ${orders.length} waiting orders on ${account.name}?`,
                text: "This includes every stop-loss, so open positions lose that protection.",
                action: "Cancel all orders",
                isDangerous: true,
              });
              if (isSure) cancelAll.mutate();
            }}
          >
            Cancel all
          </Button>
        )
      }
    >
      {!orders?.length ? (
        <Empty>{orders ? "No waiting orders" : "Loading"}</Empty>
      ) : (
        <Table className="narrow">
          <TableHeader>
            <TableRow>
              <TableHead>Order</TableHead>
              <TableHead>Side</TableHead>
              <TableHead className={right}>Price</TableHead>
              <TableHead className={right}>Leverage</TableHead>
              <TableHead className={right}>Quantity, BTC</TableHead>
              <TableHead className={right}>Filled, BTC</TableHead>
              <TableHead className={right}>Reserved</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>Placed</TableHead>
              <TableHead />
            </TableRow>
          </TableHeader>
          <TableBody>
            {orders.map((order) => (
              <TableRow key={order.id}>
                <TableCell>{ORDER_TYPES[order.type]}</TableCell>
                <TableCell>
                  {order.action === "open" ? "Open" : "Close"} <Side side={order.position_side} />
                </TableCell>
                <TableCell className={right}>
                  {formatPrice(order.limit_price ?? order.trigger_price ?? "0")}
                </TableCell>
                <TableCell className={right}>
                  {order.leverage ? `${order.leverage}x` : "–"}
                </TableCell>
                <TableCell className={right}>{formatQuantity(order.quantity)}</TableCell>
                <TableCell className={right}>{formatQuantity(order.filled_quantity)}</TableCell>
                <TableCell className={right}>{formatMoney(order.reserved_margin)}</TableCell>
                <TableCell>{ORDER_STATUSES[order.status]}</TableCell>
                <TableCell>{formatDateTime(order.created_at)}</TableCell>
                <TableCell className={right}>
                  <Button
                    variant="secondary"
                    size="xs"
                    disabled={cancelOne.isPending}
                    onClick={async () => {
                      if (await guard(`This cancels an order: ${describeOrder(order)}.`)) {
                        cancelOne.mutate(order);
                      }
                    }}
                  >
                    Cancel order
                  </Button>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </Panel>
  );
}
