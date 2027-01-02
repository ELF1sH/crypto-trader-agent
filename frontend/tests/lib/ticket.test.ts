import { describe, expect, it } from "vitest";
import { Decimal } from "@/lib/decimal";
import { quantityForShare, reviewDraft, type Draft, type Situation } from "@/lib/trading/ticket";
import { ACCOUNT, BOOK, INSTRUMENT, position } from "../samples";

const OPEN: Draft = {
  side: "long",
  action: "open",
  type: "market",
  quantity: "0.1",
  leverage: "20",
  price: "",
};
const CLOSE: Draft = { ...OPEN, action: "close" };
const situation = (change: Partial<Situation> = {}): Situation => ({
  account: ACCOUNT,
  positions: [],
  instrument: INSTRUMENT,
  lastPrice: "100000",
  book: BOOK,
  ...change,
});
const holding = situation({ positions: [position()] });
const review = (change: Partial<Draft>, where = situation(), base = OPEN) =>
  reviewDraft({ ...base, ...change }, where);

describe("opening", () => {
  // The first step of the worked example in backend/docs/trading-rules.md, section 13.
  it("matches the worked example for a long", () => {
    const { estimate, errors, order } = review({});
    expect(errors).toEqual({});
    expect(estimate).toMatchObject({ notes: [] });
    expect(String(estimate!.margin)).toBe("500");
    expect(String(estimate!.fee)).toBe("5");
    expect(String(estimate!.liquidation)).toBe("95381.6");
    expect(order).toEqual({
      symbol: "BTCUSDT",
      position_side: "long",
      action: "open",
      type: "market",
      quantity: "0.1",
      leverage: 20,
    });
  });

  it("matches the worked example for a short", () => {
    const book = { ...BOOK, bids: [["100000", "5"] as [string, string]] };
    const { estimate } = review({ side: "short" }, situation({ book }));
    expect(String(estimate!.liquidation)).toBe("104581.6");
  });

  it("matches the worked example when adding to a position", () => {
    const book = { ...BOOK, asks: [["98000", "5"] as [string, string]] };
    const { estimate } = review({}, situation({ book, positions: [position()] }));
    expect(String(estimate!.liquidation)).toBe("94427.8");
  });

  it("matches the worked example when the added order has another leverage", () => {
    const book = { ...BOOK, asks: [["98000", "5"] as [string, string]] };
    const first = position({ leverage: "5", margin: "2000" });
    const { estimate } = review({}, situation({ book, positions: [first] }));
    expect(String(estimate!.liquidation)).toBe("86897.6");
    expect(estimate!.notes).toEqual(["Adds to the open long at 5x. Together they have 7.95x."]);
    const other = situation({ positions: [position({ side: "short", leverage: "5" })] });
    expect(review({}, other).estimate!.notes).toEqual([]);
  });

  it("uses the leverage of the order for the margin", () => {
    const { estimate, order } = review({ leverage: "5" });
    expect(String(estimate!.margin)).toBe("2000");
    expect(order).toMatchObject({ leverage: 5 });
    // 10,000 of margin and 5 of fees do not fit.
    expect(review({ leverage: "1" }).errors.quantity).toContain("does not cover");
  });

  it.each(["", "0", "21", "2.5", "-1", "1e1", "abc"])("refuses a leverage of %o", (leverage) => {
    const { errors, estimate, order } = review({ leverage });
    expect(errors.leverage).toBe("Enter a whole number from 1 to 20.");
    expect([estimate, order]).toEqual([null, null]);
  });

  it("walks through the book and says when it is too small", () => {
    const deep = review({ quantity: "1" }).estimate!;
    expect(String(deep.price)).toBe("100005");
    const tooDeep = review({ quantity: "2" }).estimate!;
    expect(tooDeep.notes[0]).toContain("only 1.5 BTC");
  });

  it("charges the maker fee for the part of a limit order that waits", () => {
    const waiting = review({ type: "limit", price: "90000" });
    expect(String(waiting.estimate!.fee)).toBe("1.8");
    expect(waiting.estimate!.notes[0]).toContain("Waits until the price reaches 90,000.0");
    expect(waiting.order).toMatchObject({ limit_price: "90000" });
    const both = review({ type: "limit", price: "100000", quantity: "0.7" }).estimate!;
    expect(both.notes[0]).toContain("0.5 BTC fills at once");
    // 50,000 at the taker rate and 20,000 at the maker rate.
    expect(String(both.fee)).toBe("29");
  });

  it.each([
    [{ quantity: "" }, "quantity", "Enter a quantity"],
    [{ quantity: "abc" }, "quantity", "Enter a quantity"],
    [{ quantity: "-1" }, "quantity", "Enter a quantity"],
    [{ quantity: "1e3" }, "quantity", "Enter a quantity"],
    [{ quantity: "0" }, "quantity", "Enter a quantity"],
    [{ quantity: "0.0005" }, "quantity", "steps of 0.001"],
    [{ type: "limit", price: "" }, "price", "Enter a price"],
    [{ type: "limit", price: "90000.05" }, "price", "steps of 0.1"],
    [{ type: "limit", price: "10000", quantity: "0.001" }, "quantity", "at least 50.00"],
    [{ quantity: "2.5" }, "quantity", undefined],
  ] as const)("checks %o", (change, field, text) => {
    const { errors, order } = review(change as Partial<Draft>);
    if (text === undefined) return expect(errors).toEqual({});
    expect(errors[field]).toContain(text);
    expect(order).toBeNull();
  });

  it("refuses more than the free balance covers, fee included", () => {
    // One coin needs 5,000.25 of margin and 50 of fees.
    const enough = situation({ account: { ...ACCOUNT, free_balance: "5050.2525" } });
    const short = situation({ account: { ...ACCOUNT, free_balance: "5050.25" } });
    expect(review({ quantity: "1" }, enough).errors).toEqual({});
    expect(review({ quantity: "1" }, short).errors.quantity).toContain("does not cover");
  });
});

describe("closing", () => {
  it("needs a position on the same side", () => {
    expect(review({}, situation(), CLOSE).errors.order).toContain("no open long position");
    expect(review({ side: "short" }, holding, CLOSE).errors.order).toContain("no open short");
  });

  it.each(["20", "abc", ""])("sends no leverage when %o is left in the form", (leverage) => {
    const { order, errors } = review({ leverage }, holding, CLOSE);
    expect(errors).toEqual({});
    expect(order).not.toHaveProperty("leverage");
  });

  it("shows the profit, and closes no more than is open", () => {
    const { estimate } = review({ quantity: "5" }, holding, CLOSE);
    expect(String(estimate!.profit)).toBe("-1");
    expect(estimate!.notes[0]).toContain("only the 0.1 BTC");
  });

  it.each([
    ["long", "stop_loss", "99000", true],
    ["long", "stop_loss", "101000", false],
    ["long", "stop_loss", "100000", false],
    ["long", "take_profit", "101000", true],
    ["long", "take_profit", "99000", false],
    ["short", "stop_loss", "101000", true],
    ["short", "stop_loss", "99000", false],
    ["short", "take_profit", "99000", true],
    ["short", "take_profit", "101000", false],
  ] as const)("a %s %s at %s is right: %s", (side, type, price, isRight) => {
    const where = situation({ positions: [position({ side })] });
    const { errors, order } = review({ side, type, price }, where, CLOSE);
    expect(errors.price === undefined).toBe(isRight);
    if (isRight) expect(order).toMatchObject({ trigger_price: price, action: "close" });
    else expect(order).toBeNull();
  });
});

describe("a share of what is possible", () => {
  it("takes a part of the position, or all of it", () => {
    expect(quantityForShare(CLOSE, 1, holding)).toBe("0.1");
    expect(quantityForShare(CLOSE, 0.25, holding)).toBe("0.025");
    expect(quantityForShare(CLOSE, 1, situation())).toBe("0");
  });

  it("grows with the leverage, and waits for one that is allowed", () => {
    expect(quantityForShare({ ...OPEN, leverage: "1" }, 0.5, situation())).toBe("0.049");
    expect(quantityForShare({ ...OPEN, leverage: "10" }, 0.5, situation())).toBe("0.497");
    expect(quantityForShare({ ...OPEN, leverage: "50" }, 0.5, situation())).toBe("0.1");
  });

  it.each(["market", "limit"] as const)("always gives a %s order that fits", (type) => {
    for (const free of ["7", "60", "999.99", "10000", "123456.78"]) {
      for (const side of ["long", "short"] as const) {
        for (const leverage of ["1", "3", "20"]) {
          const price = type === "limit" ? "99995" : "";
          const draft: Draft = { ...OPEN, side, type, price, leverage };
          const where = situation({ account: { ...ACCOUNT, free_balance: free } });
          const quantity = quantityForShare(draft, 1, where);
          if (new Decimal(quantity).lt("0.001")) continue;
          expect(reviewDraft({ ...draft, quantity }, where).errors).toEqual({});
        }
      }
    }
  });
});
