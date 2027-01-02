import { Decimal, type Amount } from "./decimal";

const MINUS = "−";

function group(digits: string): string {
  const [whole, part] = digits.split(".");
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return part === undefined ? grouped : `${grouped}.${part}`;
}

interface NumberStyle {
  digits?: number;
  /** Keep only the digits that are needed, up to `digits`. */
  short?: boolean;
  /** Also show a plus. */
  signed?: boolean;
}

export function formatNumber(value: Amount, style: NumberStyle = {}): string {
  const { digits = 2, short = false, signed = false } = style;
  const rounded = new Decimal(value).toDecimalPlaces(digits, Decimal.ROUND_HALF_UP);
  const text = group(short ? rounded.abs().toFixed() : rounded.abs().toFixed(digits));
  if (rounded.isZero()) return text;
  return (rounded.isNegative() ? MINUS : signed ? "+" : "") + text;
}

export const formatMoney = (value: Amount, signed = false) => formatNumber(value, { signed });
export const formatPrice = (value: Amount) => formatNumber(value, { digits: 1 });
export const formatQuantity = (value: Amount) => formatNumber(value, { digits: 8, short: true });
export const formatLeverage = (value: Amount) =>
  `${formatNumber(value, { digits: 2, short: true })}x`;
export const formatPercent = (share: Amount, { digits = 2, signed = false }: NumberStyle = {}) =>
  `${formatNumber(new Decimal(share).mul(100), { digits, signed })}%`;

/** 1,234,567 becomes 1.23M. For overviews only. */
export function formatCompact(value: Amount): string {
  const number = new Decimal(value);
  for (const [size, unit] of [
    [1e12, "T"],
    [1e9, "B"],
    [1e6, "M"],
    [1e3, "K"],
  ] as const) {
    if (number.abs().gte(size)) return formatNumber(number.div(size)) + unit;
  }
  return formatNumber(number);
}

export function formatBytes(bytes: number): string {
  if (bytes >= 1e9) return `${(bytes / 1e9).toFixed(1)} GB`;
  return `${(bytes / 1e6).toFixed(0)} MB`;
}

// Every time in the dashboard is UTC, the same as in the API, the logs and the daily candles.
const dateTime = new Intl.DateTimeFormat("en-GB", {
  timeZone: "UTC",
  day: "2-digit",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
});
const day = new Intl.DateTimeFormat("en-GB", {
  timeZone: "UTC",
  day: "2-digit",
  month: "short",
  year: "numeric",
});
const clock = new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", timeStyle: "medium" });

export const formatDateTime = (time: string | number) => dateTime.format(new Date(time));
export const formatDay = (time: string | number) => day.format(new Date(time));
export const formatClock = (time: string | number) => clock.format(new Date(time));

/** 95 becomes "1 min 35 s". */
export function formatDuration(seconds: number): string {
  const total = Math.max(0, Math.round(seconds));
  const units: [number, string][] = [
    [Math.floor(total / 86_400), "d"],
    [Math.floor(total / 3_600) % 24, "h"],
    [Math.floor(total / 60) % 60, "min"],
    [total % 60, "s"],
  ];
  const first = units.findIndex(([count]) => count > 0);
  if (first === -1) return "0 s";
  return units
    .slice(first, first + 2)
    .filter(([count]) => count > 0)
    .map(([count, unit]) => `${count} ${unit}`)
    .join(" ");
}
