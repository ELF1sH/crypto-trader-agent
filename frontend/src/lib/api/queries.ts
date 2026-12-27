import { infiniteQueryOptions, keepPreviousData, queryOptions } from "@tanstack/react-query";
import { api, read } from "./client";
import {
  INTERVAL_SECONDS,
  type Account,
  type Candle,
  type Interval,
  type OrderBook,
  type OrderStatus,
} from "./types";

/**
 * Every request the pages make. Live messages write into the same cache, see live/apply.ts, so a
 * component never has to know where its data came from.
 */
export const keys = {
  ticker: ["ticker"] as const,
  orderBook: ["order-book"] as const,
  status: ["status"] as const,
  accounts: ["accounts"] as const,
  account: (id: string) => ["account", id] as const,
  openPositions: (id: string) => ["account", id, "open-positions"] as const,
  waitingOrders: (id: string) => ["account", id, "waiting-orders"] as const,
  history: (id: string) => ["account", id, "history"] as const,
};

const PAGE = 50;
const byAccount = (id: string) => ({ path: { account_id: id } });

// --- Market -----------------------------------------------------------------------------------

export const instrumentQuery = queryOptions({
  queryKey: ["instrument"],
  queryFn: ({ signal }) => read(api.GET("/api/v1/market/instruments", { signal })),
  select: (instruments) => instruments.find(({ symbol }) => symbol === "BTCUSDT"),
  staleTime: Infinity,
});

export const tickerQuery = queryOptions({
  queryKey: keys.ticker,
  queryFn: ({ signal }) => read(api.GET("/api/v1/market/ticker", { signal })),
  staleTime: Infinity,
});

export const orderBookQuery = queryOptions({
  queryKey: keys.orderBook,
  // The client loses that a level is a pair of price and quantity.
  queryFn: async ({ signal }) =>
    (await read(api.GET("/api/v1/market/order-book", { signal }))) as OrderBook,
  staleTime: Infinity,
});

export const statusQuery = queryOptions({
  queryKey: keys.status,
  queryFn: ({ signal }) => read(api.GET("/api/v1/system/status", { signal })),
  staleTime: Infinity,
});

interface CandleRange {
  interval: Interval;
  start?: string;
  end?: string;
  limit?: number;
}

export async function fetchCandles(range: CandleRange, signal?: AbortSignal): Promise<Candle[]> {
  const query = { limit: 1000, ...range };
  return (await read(api.GET("/api/v1/market/candles", { params: { query }, signal }))).items;
}

export function fetchIndicators(
  range: CandleRange & { names: string },
  signal?: AbortSignal,
): Promise<{ times: string[]; values: Record<string, (string | null)[]> }> {
  const query = { limit: 1000, ...range };
  return read(api.GET("/api/v1/market/indicators", { params: { query }, signal }));
}

/** The finished candles of the last 24 hours, for the day's change, high, low and volume. */
export const dayCandlesQuery = queryOptions({
  queryKey: ["day-candles"],
  queryFn: ({ signal }) => fetchCandles({ interval: "5m", limit: 288 }, signal),
  refetchInterval: 60_000,
});

export const metricsQuery = (limit: number) =>
  queryOptions({
    queryKey: ["metrics", limit],
    queryFn: async ({ signal }) =>
      (await read(api.GET("/api/v1/market/metrics", { params: { query: { limit } }, signal })))
        .items,
    refetchInterval: 60_000,
    placeholderData: keepPreviousData,
  });

export const fundingQuery = queryOptions({
  queryKey: ["funding"],
  queryFn: async ({ signal }) =>
    (
      await read(
        api.GET("/api/v1/market/funding-rates", { params: { query: { limit: 90 } }, signal }),
      )
    ).items,
  refetchInterval: 60_000,
});

export const fearGreedQuery = queryOptions({
  queryKey: ["fear-greed"],
  queryFn: ({ signal }) =>
    read(api.GET("/api/v1/market/fear-greed", { params: { query: { limit: 90 } }, signal })),
  refetchInterval: 10 * 60_000,
});

export const dataHealthQuery = queryOptions({
  queryKey: ["data-health"],
  queryFn: ({ signal }) => read(api.GET("/api/v1/system/data-health", { signal })),
  refetchInterval: 10_000,
});

// --- Accounts ---------------------------------------------------------------------------------

export const accountsQuery = queryOptions({
  queryKey: keys.accounts,
  queryFn: ({ signal }) => read(api.GET("/api/v1/accounts", { signal })),
  refetchInterval: 5_000,
});

export const accountQuery = (id: string) =>
  queryOptions({
    queryKey: keys.account(id),
    queryFn: ({ signal }) =>
      read(api.GET("/api/v1/accounts/{account_id}", { params: byAccount(id), signal })),
  });

export const openPositionsQuery = (id: string) =>
  queryOptions({
    queryKey: keys.openPositions(id),
    queryFn: async ({ signal }) => {
      const params = { ...byAccount(id), query: { status: "open" as const, limit: 1000 } };
      return (await read(api.GET("/api/v1/accounts/{account_id}/positions", { params, signal })))
        .items;
    },
  });

export const waitingOrdersQuery = (id: string) =>
  queryOptions({
    queryKey: keys.waitingOrders(id),
    queryFn: async ({ signal }) => {
      const status: OrderStatus[] = ["pending", "open", "partially_filled"];
      const params = { ...byAccount(id), query: { status, limit: 1000 } };
      return (await read(api.GET("/api/v1/accounts/{account_id}/orders", { params, signal })))
        .items;
    },
  });

export const statisticsQuery = (id: string) =>
  queryOptions({
    queryKey: [...keys.history(id), "statistics"],
    queryFn: ({ signal }) =>
      read(api.GET("/api/v1/accounts/{account_id}/stats", { params: byAccount(id), signal })),
    refetchInterval: 30_000,
  });

const pages = {
  initialPageParam: undefined as string | undefined,
  getNextPageParam: (page: { next_cursor?: string | null }) => page.next_cursor ?? undefined,
};

export const ordersQuery = (id: string) =>
  infiniteQueryOptions({
    queryKey: [...keys.history(id), "orders"],
    queryFn: ({ signal, pageParam: cursor }) => {
      const params = { ...byAccount(id), query: { limit: PAGE, cursor } };
      return read(api.GET("/api/v1/accounts/{account_id}/orders", { params, signal }));
    },
    ...pages,
  });

export const positionsQuery = (id: string) =>
  infiniteQueryOptions({
    queryKey: [...keys.history(id), "positions"],
    queryFn: ({ signal, pageParam: cursor }) => {
      const params = { ...byAccount(id), query: { limit: PAGE, cursor } };
      return read(api.GET("/api/v1/accounts/{account_id}/positions", { params, signal }));
    },
    ...pages,
  });

export const tradesQuery = (id: string) =>
  infiniteQueryOptions({
    queryKey: [...keys.history(id), "trades"],
    queryFn: ({ signal, pageParam: cursor }) => {
      const params = { ...byAccount(id), query: { limit: PAGE, cursor } };
      return read(api.GET("/api/v1/accounts/{account_id}/trades", { params, signal }));
    },
    ...pages,
  });

export const ledgerQuery = (id: string) =>
  infiniteQueryOptions({
    queryKey: [...keys.history(id), "ledger"],
    queryFn: ({ signal, pageParam: cursor }) => {
      const params = { ...byAccount(id), query: { limit: PAGE, cursor } };
      return read(api.GET("/api/v1/accounts/{account_id}/ledger", { params, signal }));
    },
    ...pages,
  });

export const apiKeysQuery = (id: string) =>
  queryOptions({
    queryKey: ["account", id, "api-keys"],
    queryFn: ({ signal }) =>
      read(api.GET("/api/v1/accounts/{account_id}/api-keys", { params: byAccount(id), signal })),
  });

// --- Balance over time ------------------------------------------------------------------------

export const RANGES = { "24h": 86_400, "7d": 7 * 86_400, "30d": 30 * 86_400, all: Infinity };
export type Range = keyof typeof RANGES;

/** The history of an account counts from its last reset, the same as its statistics. */
export const countedSince = (account: Pick<Account, "created_at" | "last_reset_at">) =>
  account.last_reset_at ?? account.created_at;

/** The finest step that still fits into one answer of 1,000 rows. */
export function equityStep(seconds: number): "5m" | "1h" | "1d" {
  if (seconds <= 1000 * INTERVAL_SECONDS["5m"]) return "5m";
  return seconds <= 1000 * INTERVAL_SECONDS["1h"] ? "1h" : "1d";
}

export const equityQuery = (
  account: Pick<Account, "id" | "created_at" | "last_reset_at">,
  range: Range,
  step?: "5m" | "1h" | "1d",
) =>
  queryOptions({
    queryKey: [...keys.history(account.id), "equity", range, step ?? "auto", countedSince(account)],
    queryFn: async ({ signal }) => {
      const now = Date.now();
      const since = Math.max(Date.parse(countedSince(account)), now - RANGES[range] * 1000);
      const interval = step ?? equityStep((now - since) / 1000);
      const start = new Date(since).toISOString();
      const params = { ...byAccount(account.id), query: { interval, start, limit: 1000 } };
      return (await read(api.GET("/api/v1/accounts/{account_id}/equity", { params, signal })))
        .items;
    },
    refetchInterval: 60_000,
    placeholderData: keepPreviousData,
  });
