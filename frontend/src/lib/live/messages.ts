import type {
  Account,
  Candle,
  EngineStatus,
  Order,
  OrderBook,
  Position,
  Ticker,
  Trade,
} from "../api/types";

interface AccountSnapshot {
  account: Account;
  positions: Position[];
  orders: Order[];
}

/** What the exchange sends over its WebSocket. See backend/docs/api.md, section 7. */
export type LiveMessage = { channel: string } & (
  | { type: "snapshot"; data: Ticker | OrderBook | EngineStatus | Candle | AccountSnapshot }
  | { type: "ticker"; data: Ticker }
  | { type: "order_book"; data: OrderBook }
  | { type: "status"; data: EngineStatus }
  | { type: "candle"; data: Candle }
  | { type: "order_updated"; data: Order }
  | { type: "trade_created"; data: Trade }
  | { type: "position_updated"; data: Position }
  | { type: "balance_updated"; data: Account }
  | { type: "recovery_finished"; data: Trade[] }
  | { type: "subscribed" | "unsubscribed"; data: string[] }
  | { type: "error"; data: { code: string; message: string } }
);
