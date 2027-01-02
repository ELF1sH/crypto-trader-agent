"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useRef, useState } from "react";
import { toast } from "sonner";
import { api, ApiError, errorText, read } from "../api/client";
import { keys } from "../api/queries";
import type { NewOrder, Order } from "../api/types";
import { formatPrice, formatQuantity } from "../format";
import { randomId } from "../ids";
import { useLiveMessages } from "../live/provider";
import { ORDER_TYPES, REJECT_REASONS } from "../words";

const SEND_ATTEMPTS = 4;
const ASK_EVERY_MS = 2_000;
const ASK_TIMES = 10;
const pause = (ms: number) => new Promise((done) => setTimeout(done, ms));

/** The answer got lost on the way, so the order may or may not have arrived. */
const isUnknown = (error: unknown) =>
  error instanceof ApiError &&
  (error.status === 0 || error.status >= 500) &&
  error.code !== "prices_stale";

/**
 * Places an order and shows what became of it. The exchange first only confirms that it has the
 * order; the result follows as a live message. Every order has an ID of its own, so sending it
 * again after a lost answer can never place it twice.
 */
export function usePlaceOrder(accountId: string) {
  const cache = useQueryClient();
  const [isSending, setIsSending] = useState(false);
  const waiting = useRef(new Map<string, (order: Order) => void>());

  useLiveMessages((message) => {
    if (message.type !== "order_updated") return;
    const order = message.data;
    if (order.status !== "pending") waiting.current.get(order.client_order_id ?? "")?.(order);
  });

  const place = useCallback(
    async (order: NewOrder): Promise<boolean> => {
      const id = randomId();
      const path = { account_id: accountId };
      const result = new Promise<Order>((resolve) => waiting.current.set(id, resolve));
      setIsSending(true);
      toast.loading(`Sending: ${describeOrder(order)}`, { id });
      try {
        const placed = await send(path, { ...order, client_order_id: id });
        toast.loading(`Placed: ${describeOrder(order)}`, { id });
        void Promise.race([result, askForResult(path, placed.id)]).then(
          (final) => {
            showResult(id, final);
            void cache.invalidateQueries({ queryKey: keys.account(accountId) });
          },
          () => toast.warning("The order was placed, but its result is not known yet.", { id }),
        );
        return true;
      } catch (error) {
        toast.error(
          isUnknown(error)
            ? `It is not known whether the order was placed. Check the orders before trying again. ${errorText(error)}`
            : errorText(error),
          { id, duration: 10_000 },
        );
        return false;
      } finally {
        setIsSending(false);
        setTimeout(() => waiting.current.delete(id), ASK_EVERY_MS * (ASK_TIMES + 1));
      }
    },
    [accountId, cache],
  );
  return { place, isSending };
}

async function send(path: { account_id: string }, order: NewOrder): Promise<Order> {
  for (let attempt = 1; ; attempt++) {
    try {
      const params = { path };
      return await read(api.POST("/api/v1/accounts/{account_id}/orders", { params, body: order }));
    } catch (error) {
      if (!isUnknown(error) || attempt === SEND_ATTEMPTS) throw error;
      await pause(500 * attempt);
    }
  }
}

/** For the case that live messages do not arrive. */
async function askForResult(path: { account_id: string }, orderId: string): Promise<Order> {
  for (let attempt = 1; attempt <= ASK_TIMES; attempt++) {
    await pause(ASK_EVERY_MS);
    try {
      const params = { path: { ...path, order_id: orderId } };
      const order = await read(
        api.GET("/api/v1/accounts/{account_id}/orders/{order_id}", { params }),
      );
      if (order.status !== "pending") return order;
    } catch (error) {
      if (!isUnknown(error)) throw error;
    }
  }
  throw new Error("no result");
}

function showResult(id: string, order: Order): void {
  const text = describeOrder(order);
  switch (order.status) {
    case "rejected":
      toast.error(`Rejected: ${text}`, {
        id,
        description: order.reject_reason ? REJECT_REASONS[order.reject_reason] : undefined,
        duration: 10_000,
      });
      return;
    case "open":
      toast.success(`Waiting: ${text}`, { id });
      return;
    case "cancelled":
    case "partially_filled": {
      const filled = `${formatQuantity(order.filled_quantity)} of ${formatQuantity(order.quantity)} BTC filled`;
      const rest = order.status === "cancelled" ? "the rest was cancelled" : "the rest is waiting";
      toast.success(`${text}: ${filled}, ${rest}`, { id });
      return;
    }
    default:
      toast.success(`Filled: ${text}`, { id });
  }
}

export function describeOrder(
  order: Pick<
    NewOrder,
    "position_side" | "action" | "type" | "quantity" | "leverage" | "limit_price" | "trigger_price"
  >,
): string {
  const price = order.limit_price ?? order.trigger_price;
  const name = ORDER_TYPES[order.type].toLowerCase();
  const leverage = order.leverage ? ` at ${order.leverage}x` : "";
  const what = `${order.action} ${order.position_side} ${formatQuantity(order.quantity)} BTC${leverage}`;
  return `${what}, ${name}${price ? ` at ${formatPrice(price)}` : ""}`;
}
