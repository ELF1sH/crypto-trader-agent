import type { components } from "./schema";

type Schemas = components["schemas"];

export type Account = Schemas["AccountOut"];
export type ApiKey = Schemas["ApiKeyOut"];
export type Candle = Schemas["CandleOut"];
export type EngineStatus = Schemas["StatusOut"];
export type Equity = Schemas["EquityOut"];
export type Instrument = Schemas["InstrumentOut"];
export type LedgerEntry = Schemas["LedgerEntryOut"];
export type NewApiKey = Schemas["NewApiKeyOut"];
export type NewOrder = Schemas["OrderIn"];
export type Order = Schemas["OrderOut"];
export type OrderBook = Schemas["OrderBookOut"];
export type Position = Schemas["PositionOut"];
export type Statistics = Schemas["StatisticsOut"];
export type Ticker = Schemas["TickerOut"];
export type Trade = Schemas["TradeOut"];

export type Interval = Schemas["Interval"];
export type OrderAction = Schemas["OrderAction"];
export type OrderStatus = Schemas["OrderStatus"];
export type OrderType = Schemas["OrderType"];
export type PositionSide = Schemas["PositionSide"];
export type RejectReason = Schemas["RejectReason"];
export type Liquidity = Schemas["Liquidity"];

export const INTERVALS = ["1m", "5m", "15m", "1h", "4h", "1d"] as const satisfies Interval[];
export const INTERVAL_SECONDS: Record<Interval, number> = {
  "1m": 60,
  "5m": 300,
  "15m": 900,
  "1h": 3_600,
  "4h": 14_400,
  "1d": 86_400,
};

const UNFINISHED = new Set<OrderStatus>(["pending", "open", "partially_filled"]);
export const isUnfinished = (order: Pick<Order, "status">) => UNFINISHED.has(order.status);
