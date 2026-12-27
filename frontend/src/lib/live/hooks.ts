"use client";

import { useQuery } from "@tanstack/react-query";
import {
  accountQuery,
  openPositionsQuery,
  orderBookQuery,
  statusQuery,
  tickerQuery,
  waitingOrdersQuery,
} from "../api/queries";
import { useChannel, useLiveState } from "./provider";

export function useTicker() {
  useChannel("ticker");
  return useQuery(tickerQuery).data;
}

export function useOrderBook() {
  useChannel("order_book");
  return useQuery(orderBookQuery).data;
}

export type ExchangeStatus = "connecting" | "live" | "stale" | "recovering" | "offline";

/** While the page is `connecting` or `offline`, nothing on it is sure to be up to date. */
export function useExchangeStatus(): ExchangeStatus {
  useChannel("status");
  const connection = useLiveState();
  const status = useQuery(statusQuery).data?.status;
  if (connection !== "connected") return connection;
  return status ?? "connecting";
}

export function useAccount(id: string) {
  useChannel(`account:${id}`);
  return {
    account: useQuery(accountQuery(id)),
    positions: useQuery(openPositionsQuery(id)).data,
    orders: useQuery(waitingOrdersQuery(id)).data,
  };
}
