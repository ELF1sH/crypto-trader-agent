import { describe, expect, it } from "vitest";
import { addPrice, joinPages, mergeBars, openTime } from "@/components/chart/candles";
import { accountColors } from "@/lib/accounts";
import { equityStep } from "@/lib/api/queries";
import type { Candle } from "@/lib/api/types";
import { parseAmount } from "@/lib/decimal";
import {
  formatCompact,
  formatDuration,
  formatLeverage,
  formatMoney,
  formatPercent,
  formatPrice,
  formatQuantity,
} from "@/lib/format";
import { NO_SERIES, SERIES } from "@/lib/theme";
import { ACCOUNT } from "../samples";

describe("numbers on the screen", () => {
  it.each([
    [formatMoney("1234567.895"), "1,234,567.90"],
    [formatMoney("-0.001"), "0.00"],
    [formatMoney("-1234.5"), "−1,234.50"],
    [formatMoney("12", true), "+12.00"],
    [formatMoney("99999999999999999.99"), "99,999,999,999,999,999.99"],
    [formatPrice("100000"), "100,000.0"],
    [formatQuantity("0.00100000"), "0.001"],
    [formatQuantity("1200"), "1,200"],
    [formatLeverage("20"), "20x"],
    [formatLeverage("7.95180723"), "7.95x"],
    [formatLeverage("7.5"), "7.5x"],
    [formatPercent("0.05"), "5.00%"],
    [formatPercent("-0.12345", { signed: true }), "−12.35%"],
    [formatCompact("6460000000"), "6.46B"],
    [formatCompact("999"), "999.00"],
    [formatDuration(0), "0 s"],
    [formatDuration(95), "1 min 35 s"],
    [formatDuration(3600), "1 h"],
    [formatDuration(90_061), "1 d 1 h"],
  ])("shows %s", (shown, expected) => expect(shown).toBe(expected));

  it("reads typed numbers exactly", () => {
    expect(parseAmount(" 0,1 ")?.toFixed()).toBe("0.1");
    expect(parseAmount("0.1234567890123456789")?.toFixed()).toBe("0.1234567890123456789");
    for (const text of ["", ".", "1.2.3", "1,000.5", "-1", "+1", "0x10", "NaN", "Infinity"]) {
      expect(parseAmount(text)).toBeNull();
    }
  });
});

describe("candles", () => {
  const candle = (time: string, close: string) =>
    ({ open_time: time, open: "1", high: "3", low: "1", close, volume: "2" }) as Candle;

  it("joins pages without repeating a candle", () => {
    const newer = [candle("2026-01-01T00:01:00Z", "2"), candle("2026-01-01T00:02:00Z", "3")];
    const older = [candle("2026-01-01T00:00:00Z", "1"), candle("2026-01-01T00:01:00Z", "9")];
    expect(joinPages([newer, older]).map(({ close }) => close)).toEqual([1, 2, 3]);
  });

  it("builds the open candle from prices", () => {
    let bar = addPrice(null, 60, 10);
    bar = addPrice(bar, 60, 12);
    bar = addPrice(bar, 60, 9);
    expect(bar).toMatchObject({ time: 60, open: 10, high: 12, low: 9, close: 9 });
    expect(addPrice(bar, 0, 99)).toBe(bar);
    expect(addPrice(bar, 120, 11)).toMatchObject({ time: 120, open: 11, high: 11, low: 11 });
  });

  it("merges small candles", () => {
    const bars = joinPages([
      [candle("2026-01-01T00:00:00Z", "1"), candle("2026-01-01T00:01:00Z", "2")],
    ]);
    expect(mergeBars(7, bars)).toEqual({ time: 7, open: 1, high: 3, low: 1, close: 2, volume: 4 });
    expect(mergeBars(7, [])).toBeNull();
    expect(openTime(Date.parse("2026-01-01T05:59:59Z") / 1000, "4h")).toBe(
      Date.parse("2026-01-01T04:00:00Z") / 1000,
    );
  });
});

describe("accounts", () => {
  const account = (id: string, day: number, status: "active" | "closed" = "active") => ({
    ...ACCOUNT,
    id,
    status,
    created_at: `2026-01-0${day}T00:00:00Z`,
  });

  it("keeps the color of an account when newer ones are added", () => {
    const first = [account("a", 1), account("b", 2)];
    expect([...accountColors(first).values()]).toEqual([SERIES[0], SERIES[1]]);
    const more = accountColors([account("c", 3), ...first]);
    expect([more.get("a"), more.get("b"), more.get("c")]).toEqual(SERIES.slice(0, 3));
  });

  it("never gives two accounts the same color", () => {
    const many = Array.from({ length: 8 }, (_, index) => account(String(index), index + 1));
    const colors = [...accountColors(many).values()];
    expect(colors.slice(0, 6)).toEqual([...SERIES]);
    expect(colors.slice(6)).toEqual([NO_SERIES, NO_SERIES]);
    expect(accountColors([account("x", 1, "closed")]).size).toBe(0);
  });

  it("always fits the history into one answer", () => {
    for (const days of [0.1, 1, 3, 7, 30, 41, 60, 365, 900]) {
      const step = equityStep(days * 86_400);
      expect((days * 86_400) / { "5m": 300, "1h": 3_600, "1d": 86_400 }[step]).toBeLessThanOrEqual(
        1000,
      );
    }
  });
});
