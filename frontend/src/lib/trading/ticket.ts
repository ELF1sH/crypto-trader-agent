import type {
  Account,
  Instrument,
  NewOrder,
  OrderAction,
  OrderBook,
  OrderType,
  Position,
  PositionSide,
} from "../api/types";
import { Decimal, floorToStep, isOnStep, parseAmount, ZERO } from "../decimal";
import { formatLeverage, formatMoney, formatPrice, formatQuantity } from "../format";
import {
  affordableQuantity,
  averageLeverage,
  bookSide,
  liquidationPrice,
  walkBook,
} from "./formulas";

/** The order form without its looks: what was typed, what is wrong with it, and what it would do. */
export interface Draft {
  side: PositionSide;
  action: OrderAction;
  type: Exclude<OrderType, "liquidation">;
  quantity: string;
  /** Only for opening orders. */
  leverage: string;
  /** The limit or trigger price. */
  price: string;
}

export interface Situation {
  account: Pick<Account, "free_balance">;
  positions: readonly Position[];
  instrument: Instrument;
  lastPrice: string;
  book: OrderBook;
}

export interface Estimate {
  price: Decimal;
  value: Decimal;
  fee: Decimal;
  /** What an opening order takes from the free balance, without the fee. */
  margin?: Decimal;
  liquidation?: Decimal;
  /** Before the fee. */
  profit?: Decimal;
  notes: string[];
}

export interface Review {
  errors: { quantity?: string; leverage?: string; price?: string; order?: string };
  estimate: Estimate | null;
  /** Only when nothing is wrong. */
  order: NewOrder | null;
}

export const TYPES: Record<OrderAction, readonly Draft["type"][]> = {
  open: ["market", "limit"],
  close: ["market", "limit", "stop_loss", "take_profit"],
};

export const needsPrice = (type: OrderType) => type !== "market";
const findPosition = (positions: readonly Position[], side: PositionSide) =>
  positions.find((position) => position.side === side && position.status === "open");

/** A whole number that the exchange allows, or null. */
export function parseLeverage(text: string, instrument: Instrument): Decimal | null {
  const leverage = /^\d+$/.test(text.trim()) ? new Decimal(text.trim()) : ZERO;
  return leverage.gte(1) && leverage.lte(instrument.max_leverage) ? leverage : null;
}

export function reviewDraft(draft: Draft, situation: Situation): Review {
  const { side, action, type } = draft;
  const { instrument, positions } = situation;
  const errors: Review["errors"] = {};
  const position = findPosition(positions, side);

  const quantity = parseAmount(draft.quantity);
  if (!quantity || quantity.isZero()) errors.quantity = "Enter a quantity in BTC.";
  else if (!isOnStep(quantity, instrument.quantity_step)) {
    errors.quantity = `Use steps of ${formatQuantity(instrument.quantity_step)} BTC.`;
  }
  const leverage = action === "open" ? parseLeverage(draft.leverage, instrument) : null;
  if (action === "open" && !leverage) {
    errors.leverage = `Enter a whole number from 1 to ${instrument.max_leverage}.`;
  }
  const price = needsPrice(type) ? parseAmount(draft.price) : null;
  if (needsPrice(type)) {
    if (!price || price.isZero()) errors.price = "Enter a price in USDT.";
    else if (!isOnStep(price, instrument.price_step)) {
      errors.price = `Use steps of ${formatPrice(instrument.price_step)} USDT.`;
    }
  }
  if (action === "close" && !position) {
    errors.order = `There is no open ${side} position to close.`;
  }
  if (price && !errors.price && (type === "stop_loss" || type === "take_profit")) {
    errors.price = checkTrigger(side, type, price, situation.lastPrice);
  }

  let estimate: Estimate | null = null;
  if (quantity && !errors.quantity && !errors.price && !errors.order) {
    if (action === "open") {
      const value = quantity.mul(price ?? situation.lastPrice);
      if (value.lt(instrument.min_order_value)) {
        errors.quantity = `The order must be worth at least ${formatMoney(instrument.min_order_value)} USDT.`;
      } else if (leverage) {
        estimate = estimateOpening(side, quantity, leverage, price, position, situation);
        if (estimate.margin!.add(estimate.fee).gt(situation.account.free_balance)) {
          errors.quantity = "The free balance does not cover the margin and the fee.";
        }
      }
    } else {
      estimate = estimateClosing(draft, quantity, price, position!, situation);
    }
  }

  const isFine = Object.values(errors).every((error) => error === undefined);
  const priceField = type === "limit" ? "limit_price" : "trigger_price";
  return {
    errors,
    estimate,
    order:
      isFine && quantity
        ? {
            symbol: instrument.symbol,
            position_side: side,
            action,
            type,
            quantity: quantity.toFixed(),
            ...(leverage && { leverage: leverage.toNumber() }),
            ...(price && { [priceField]: price.toFixed() }),
          }
        : null,
  };
}

function checkTrigger(
  side: PositionSide,
  type: "stop_loss" | "take_profit",
  trigger: Decimal,
  lastPrice: string,
): string | undefined {
  // A long loses when the price falls, so its stop-loss waits below. The other cases mirror it.
  const isBelow = (side === "long") === (type === "stop_loss");
  const isRight = isBelow ? trigger.lt(lastPrice) : trigger.gt(lastPrice);
  if (isRight) return undefined;
  const name = type === "stop_loss" ? "stop-loss" : "take-profit";
  return `The ${name} of a ${side} must be ${isBelow ? "below" : "above"} the last price.`;
}

function estimateOpening(
  side: PositionSide,
  quantity: Decimal,
  leverage: Decimal,
  limit: Decimal | null,
  position: Position | undefined,
  { instrument, book }: Situation,
): Estimate {
  const levels = bookSide(book, side, "open");
  const now = walkBook(
    levels,
    quantity,
    limit ? { price: limit, isBuy: side === "long" } : undefined,
  );
  const waiting = limit ? quantity.sub(now.quantity) : ZERO;
  const waitingValue = waiting.mul(limit ?? 0);
  const value = now.value.add(waitingValue);
  const filled = now.quantity.add(waiting);
  const margin = value.div(leverage);
  const fee = now.value
    .mul(instrument.taker_fee_rate)
    .add(waitingValue.mul(instrument.maker_fee_rate));

  const notes: string[] = [];
  if (limit && waiting.gt(0)) {
    notes.push(
      now.quantity.isZero()
        ? `Waits until the price reaches ${formatPrice(limit)}.`
        : `${formatQuantity(now.quantity)} BTC fills at once, the rest waits.`,
    );
  }
  if (!limit && filled.lt(quantity)) notes.push(tooLarge(filled));
  if (filled.isZero()) return { price: ZERO, value, fee, margin, notes };

  const before = {
    quantity: new Decimal(position?.quantity ?? 0),
    margin: new Decimal(position?.margin ?? 0),
    value: new Decimal(position?.quantity ?? 0).mul(position?.entry_price ?? 0),
  };
  const after = {
    quantity: before.quantity.add(filled),
    margin: before.margin.add(margin),
    value: before.value.add(value),
  };
  if (position && !leverage.eq(position.leverage)) {
    const average = averageLeverage(
      { value: before.value, leverage: position.leverage },
      { value, leverage },
    );
    notes.push(
      `Adds to the open ${side} at ${formatLeverage(position.leverage)}. Together they have ${formatLeverage(average)}.`,
    );
  }
  return {
    price: value.div(filled),
    value,
    fee,
    margin,
    liquidation: liquidationPrice(side, after, instrument),
    notes,
  };
}

function estimateClosing(
  { side, type }: Draft,
  wanted: Decimal,
  price: Decimal | null,
  position: Position,
  { instrument, book }: Situation,
): Estimate {
  const quantity = Decimal.min(wanted, position.quantity);
  const notes: string[] = [];
  if (wanted.gt(position.quantity)) {
    notes.push(`Closes only the ${formatQuantity(position.quantity)} BTC that are open.`);
  }
  let value: Decimal;
  let filled = quantity;
  let feeRate = instrument.taker_fee_rate;
  if (price) {
    value = quantity.mul(price);
    if (type === "limit") {
      const limit = { price, isBuy: side === "short" };
      const isWaiting = walkBook(bookSide(book, side, "close"), quantity, limit).quantity.isZero();
      if (isWaiting) {
        feeRate = instrument.maker_fee_rate;
        notes.push(`Waits until the price reaches ${formatPrice(price)}.`);
      } else notes.push("Fills at the best prices in the book, as far as the limit allows.");
    } else {
      notes.push(`Closes at the market price once the last price reaches ${formatPrice(price)}.`);
    }
  } else {
    const now = walkBook(bookSide(book, side, "close"), quantity);
    filled = now.quantity;
    value = now.value;
    if (filled.lt(quantity)) notes.push(tooLarge(filled));
  }
  const cost = filled.mul(position.entry_price);
  return {
    price: filled.isZero() ? ZERO : value.div(filled),
    value,
    fee: value.mul(feeRate),
    profit: side === "long" ? value.sub(cost) : cost.sub(value),
    notes,
  };
}

const tooLarge = (filled: Decimal) =>
  `The visible order book holds only ${formatQuantity(filled)} BTC. The rest is cancelled.`;

/** The quantity for a share of what is possible: of the free balance, or of the position. */
export function quantityForShare(draft: Draft, share: number, situation: Situation): string {
  const { account, instrument, positions, book, lastPrice } = situation;
  if (draft.action === "close") {
    const open = new Decimal(findPosition(positions, draft.side)?.quantity ?? 0);
    return floorToStep(open.mul(share), instrument.quantity_step).toFixed();
  }
  const leverage = parseLeverage(draft.leverage, instrument);
  if (!leverage) return draft.quantity;
  const free = new Decimal(account.free_balance).mul(share);
  const limit = draft.type === "limit" ? parseAmount(draft.price) : null;
  if (limit?.gt(0)) {
    return affordableQuantity(free, limit, leverage, instrument).toFixed();
  }
  // A large order fills at worse and worse prices, so the first guess is repeated with the price
  // it would really get. The small extra leaves room for a price that moves in the meantime.
  const levels = bookSide(book, draft.side, "open");
  let quantity = affordableQuantity(free, levels[0]?.[0] ?? lastPrice, leverage, instrument);
  for (let round = 0; round < 3 && quantity.gt(0); round++) {
    const fill = walkBook(levels, quantity);
    if (fill.quantity.isZero()) break;
    const price = fill.value.div(fill.quantity).mul("1.0005");
    quantity = affordableQuantity(free, price, leverage, instrument);
  }
  return quantity.toFixed();
}
