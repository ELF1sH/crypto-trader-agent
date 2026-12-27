import { Decimal } from "decimal.js";

// Enough digits for every product of two amounts with 8 decimal places.
Decimal.set({ precision: 40, rounding: Decimal.ROUND_HALF_EVEN, toExpNeg: -20, toExpPos: 40 });

export { Decimal };
export type Amount = Decimal | string;

export const ZERO = new Decimal(0);

/** A number typed by a person, or null. Accepts a comma as the decimal point. */
export function parseAmount(text: string): Decimal | null {
  const clean = text.trim().replace(",", ".");
  return /^(\d+\.?\d*|\.\d+)$/.test(clean) ? new Decimal(clean) : null;
}

/** Rounds down to a step, such as 0.001 BTC. */
export function floorToStep(value: Decimal, step: Amount): Decimal {
  return value.div(step).floor().mul(step);
}

export function isOnStep(value: Decimal, step: Amount): boolean {
  return value.mod(step).isZero();
}
