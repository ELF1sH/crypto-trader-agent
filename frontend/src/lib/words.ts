import type { LedgerEntry, Liquidity, OrderStatus, OrderType, RejectReason } from "./api/types";

/** The exchange's own names, in words for people. */
export const ORDER_TYPES: Record<OrderType, string> = {
  market: "Market",
  limit: "Limit",
  stop_loss: "Stop-loss",
  take_profit: "Take-profit",
  liquidation: "Liquidation",
};

export const ORDER_STATUSES: Record<OrderStatus, string> = {
  pending: "Being checked",
  open: "Waiting",
  partially_filled: "Partly filled",
  filled: "Filled",
  cancelled: "Cancelled",
  rejected: "Rejected",
};

export const REJECT_REASONS: Record<RejectReason, string> = {
  insufficient_balance: "The free balance does not cover the margin and fees.",
  no_open_position: "There is no open position to close on this side.",
  trigger_already_reached: "The price has already passed this trigger, so it would fire at once.",
  prices_stale: "Prices stopped arriving before the order could be filled.",
  engine_offline: "The trading engine was offline when the order arrived.",
};

export const LEDGER_TYPES: Record<LedgerEntry["type"], string> = {
  deposit: "Starting balance",
  fee: "Fee",
  realized_pnl: "Profit or loss",
  funding: "Funding",
  reset: "Reset",
};

export const LIQUIDITY: Record<Liquidity, string> = { maker: "Maker", taker: "Taker" };
