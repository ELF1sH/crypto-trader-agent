import { Decimal, ZERO, floorToStep, type Amount } from "../decimal";
import type { Account, Instrument, OrderBook, Position, PositionSide } from "../api/types";

/**
 * Estimates for the screen, following backend/docs/trading-rules.md. The engine does the real
 * calculation, and its result replaces these numbers.
 */

export function unrealizedPnl(
  position: Pick<Position, "side" | "entry_price" | "quantity">,
  mark: Amount,
): Decimal {
  const change = new Decimal(mark).sub(position.entry_price);
  return (position.side === "long" ? change : change.neg()).mul(position.quantity);
}

/** The account with its equity at the newest mark price. */
export function atMarkPrice(
  account: Account,
  positions: readonly Position[],
  mark: Amount | undefined,
): { equity: Decimal; unrealized: Decimal; totalReturn: Decimal } {
  const unrealized =
    mark === undefined
      ? new Decimal(account.unrealized_pnl)
      : positions.reduce((sum, position) => sum.add(unrealizedPnl(position, mark)), ZERO);
  const equity = new Decimal(account.balance).add(unrealized);
  return { equity, unrealized, totalReturn: equity.div(account.starting_balance).sub(1) };
}

/** An opening long and a closing short buy, so they use the asks. */
export function bookSide(book: OrderBook, side: PositionSide, action: "open" | "close") {
  return (side === "long") === (action === "open") ? book.asks : book.bids;
}

export interface Fill {
  quantity: Decimal;
  value: Decimal;
}

/** Fills level by level, never at a worse price than the limit. */
export function walkBook(
  levels: OrderBook["asks"],
  wanted: Decimal,
  limit?: { price: Decimal; isBuy: boolean },
): Fill {
  let quantity = ZERO;
  let value = ZERO;
  for (const [price, available] of levels) {
    if (quantity.gte(wanted)) break;
    if (limit && (limit.isBuy ? limit.price.lt(price) : limit.price.gt(price))) break;
    const part = Decimal.min(available, wanted.sub(quantity));
    quantity = quantity.add(part);
    value = value.add(part.mul(price));
  }
  return { quantity, value };
}

export function liquidationPrice(
  side: PositionSide,
  position: { quantity: Decimal; value: Decimal; margin: Decimal },
  instrument: Pick<Instrument, "maintenance_margin_rate" | "price_step">,
): Decimal {
  const { quantity, value, margin } = position;
  const rate = new Decimal(instrument.maintenance_margin_rate);
  const isLong = side === "long";
  const price = (isLong ? value.sub(margin) : value.add(margin)).div(
    quantity.mul(isLong ? new Decimal(1).sub(rate) : rate.add(1)),
  );
  if (price.lte(0)) return ZERO;
  const steps = price.div(instrument.price_step);
  return (isLong ? steps.ceil() : steps.floor()).mul(instrument.price_step);
}

/** Leverage of a position after another order, weighted by value. */
export function averageLeverage(...parts: { value: Decimal; leverage: Amount }[]): Decimal {
  const value = parts.reduce((sum, part) => sum.add(part.value), ZERO);
  const margin = parts.reduce((sum, part) => sum.add(part.value.div(part.leverage)), ZERO);
  return value.div(margin);
}

/** The largest quantity that a free balance can open at this price, fees included. */
export function affordableQuantity(
  freeBalance: Amount,
  price: Amount,
  leverage: Amount,
  instrument: Pick<Instrument, "taker_fee_rate" | "quantity_step">,
): Decimal {
  const costPerCoin = new Decimal(1).div(leverage).add(instrument.taker_fee_rate).mul(price);
  return floorToStep(Decimal.max(0, freeBalance).div(costPerCoin), instrument.quantity_step);
}
