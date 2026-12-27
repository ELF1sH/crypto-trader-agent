import type { QueryClient, QueryKey } from "@tanstack/react-query";
import { keys } from "../api/queries";
import {
  isUnfinished,
  type Account,
  type EngineStatus,
  type Order,
  type OrderBook,
  type Position,
  type Ticker,
} from "../api/types";
import type { LiveMessage } from "./messages";

/** Writes a live message into the query cache, where the pages read it. */
export function applyMessage(cache: QueryClient, message: LiveMessage): void {
  const [kind, value] = message.channel?.split(":") ?? [];
  switch (kind) {
    case "ticker":
      if (isData(message)) put<Ticker>(cache, keys.ticker, message.data as Ticker);
      return;
    case "order_book":
      if (isData(message)) put<OrderBook>(cache, keys.orderBook, message.data as OrderBook);
      return;
    case "status":
      if (isData(message)) put<EngineStatus>(cache, keys.status, message.data as EngineStatus);
      return;
    case "account":
      applyAccountMessage(cache, value, message);
  }
}

/** A request that is still on its way would bring older data than this message, so it is dropped. */
function put<T>(cache: QueryClient, queryKey: QueryKey, data: T): void {
  void cache.cancelQueries({ queryKey, exact: true }, { revert: false, silent: true });
  cache.setQueryData<T>(queryKey, data);
}

const isData = (message: LiveMessage) =>
  !["error", "subscribed", "unsubscribed"].includes(message.type);

function applyAccountMessage(cache: QueryClient, id: string, message: LiveMessage): void {
  switch (message.type) {
    case "snapshot": {
      const { account, positions, orders } = message.data as {
        account: Account;
        positions: Position[];
        orders: Order[];
      };
      put<Account>(cache, keys.account(id), account);
      put<Position[]>(cache, keys.openPositions(id), positions);
      put<Order[]>(cache, keys.waitingOrders(id), orders);
      // Messages may have been missed before this snapshot.
      void cache.invalidateQueries({ queryKey: keys.history(id) });
      return;
    }
    case "balance_updated":
      // The last message of every change, so the history is read once, after all of it.
      put<Account>(cache, keys.account(id), message.data);
      void cache.invalidateQueries({ queryKey: keys.history(id) });
      return;
    case "position_updated":
      replace(cache, keys.openPositions(id), message.data, message.data.status === "open");
      return;
    case "order_updated":
      replace(cache, keys.waitingOrders(id), message.data, isUnfinished(message.data));
  }
}

/** Newest first, like the API. Rows that no longer belong here are removed. */
function replace<T extends { id: string }>(
  cache: QueryClient,
  queryKey: QueryKey,
  row: T,
  belongs: boolean,
): void {
  const rows = cache.getQueryData<T[]>(queryKey);
  // Without a list yet, the snapshot brings it.
  if (!rows) return;
  if (!belongs) {
    put(
      cache,
      queryKey,
      rows.filter(({ id }) => id !== row.id),
    );
    return;
  }
  const isKnown = rows.some(({ id }) => id === row.id);
  const next = isKnown ? rows.map((old) => (old.id === row.id ? row : old)) : [row, ...rows];
  put(cache, queryKey, next);
}
