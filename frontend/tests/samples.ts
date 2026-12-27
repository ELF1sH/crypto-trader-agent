import type { Account, Instrument, Order, OrderBook, Position, Ticker } from "@/lib/api/types";

export const INSTRUMENT: Instrument = {
  symbol: "BTCUSDT",
  price_step: "0.1",
  quantity_step: "0.001",
  min_order_value: "50",
  max_leverage: 20,
  maker_fee_rate: "0.0002",
  taker_fee_rate: "0.0005",
  maintenance_margin_rate: "0.004",
  is_active: true,
};

export const BOOK: OrderBook = {
  symbol: "BTCUSDT",
  time: "2026-12-27T08:00:00Z",
  asks: [
    ["100000", "0.5"],
    ["100010", "1"],
  ],
  bids: [
    ["99990", "0.5"],
    ["99980", "1"],
  ],
};

export const TICKER: Ticker = {
  symbol: "BTCUSDT",
  last_price: "100000",
  mark_price: "100000",
  best_bid: "99990",
  best_ask: "100000",
  time: "2026-12-27T08:00:00Z",
  is_stale: false,
};

export const ACCOUNT: Account = {
  id: "7d0c1f9e-5a0b-4f0e-9a51-2f7f0c1b7f11",
  name: "Personal",
  status: "active",
  starting_balance: "10000",
  balance: "10000",
  free_balance: "10000",
  margin_in_use: "0",
  reserved_margin: "0",
  unrealized_pnl: "0",
  equity: "10000",
  total_return: "0",
  created_at: "2026-12-27T00:00:00Z",
  last_reset_at: null,
};

export const position = (change: Partial<Position> = {}): Position => ({
  id: "p1",
  side: "long",
  status: "open",
  quantity: "0.1",
  entry_price: "100000",
  leverage: "20",
  margin: "500",
  liquidation_price: "95381.6",
  realized_pnl: "0",
  opened_at: "2026-12-27T08:00:00Z",
  closed_at: null,
  ...change,
});

export const order = (change: Partial<Order> = {}): Order => ({
  id: "o1",
  client_order_id: null,
  position_id: null,
  position_side: "long",
  action: "open",
  type: "limit",
  status: "open",
  quantity: "0.1",
  leverage: 20,
  filled_quantity: "0",
  limit_price: "90000",
  trigger_price: null,
  reserved_margin: "451.8",
  reject_reason: null,
  created_at: "2026-12-27T08:00:00Z",
  updated_at: "2026-12-27T08:00:00Z",
  ...change,
});
