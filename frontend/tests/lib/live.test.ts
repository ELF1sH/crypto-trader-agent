import { QueryClient } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { keys } from "@/lib/api/queries";
import { applyMessage } from "@/lib/live/apply";
import { LiveConnection, type LiveState } from "@/lib/live/connection";
import type { LiveMessage } from "@/lib/live/messages";
import { ACCOUNT, order, position, TICKER } from "../samples";

class FakeSource extends EventTarget {
  isClosed = false;
  constructor(readonly url: string) {
    super();
  }
  close() {
    this.isClosed = true;
  }
  say(type: string, data: unknown = {}) {
    this.dispatchEvent(new MessageEvent(type, { data: JSON.stringify(data) }));
  }
  get channels() {
    return new URL(this.url, "http://x").searchParams.get("channels");
  }
}

describe("the connection", () => {
  let sources: FakeSource[];
  let states: LiveState[];
  let messages: LiveMessage[];
  let live: LiveConnection;
  const open = () => sources.filter(({ isClosed }) => !isClosed);

  beforeEach(() => {
    vi.useFakeTimers();
    sources = [];
    states = [];
    messages = [];
    live = new LiveConnection(
      { onMessage: (message) => messages.push(message), onState: (state) => states.push(state) },
      (url) => {
        const source = new FakeSource(url);
        sources.push(source);
        return source as unknown as EventSource;
      },
    );
  });
  afterEach(() => vi.useRealTimers());

  it("opens one stream for all channels, and only when they change", () => {
    const leave = live.use("ticker");
    const leaveAgain = live.use("ticker");
    live.use("status");
    vi.advanceTimersByTime(50);
    expect(sources.map(({ channels }) => channels)).toEqual(["status,ticker"]);
    leave();
    leave();
    vi.advanceTimersByTime(50);
    expect(sources).toHaveLength(1);
    leaveAgain();
    vi.advanceTimersByTime(50);
    expect(open().map(({ channels }) => channels)).toEqual(["status"]);
  });

  it("keeps the stream when a new page asks for the same channels", () => {
    const leave = live.use("ticker");
    vi.advanceTimersByTime(50);
    leave();
    live.use("ticker");
    vi.advanceTimersByTime(50);
    expect(sources).toHaveLength(1);
  });

  it("is connected only once the exchange has answered", () => {
    live.use("ticker");
    vi.advanceTimersByTime(50);
    sources[0].dispatchEvent(new Event("open"));
    expect(states).toEqual([]);
    sources[0].say("ready");
    sources[0].say("message", { channel: "ticker", type: "ticker", data: TICKER });
    expect(states).toEqual(["connected"]);
    expect(messages).toHaveLength(1);
  });

  it("connects again after an error, waiting longer each time", () => {
    live.use("ticker");
    vi.advanceTimersByTime(50);
    const waits = [1_000, 2_000, 4_000, 8_000, 10_000, 10_000];
    for (const [index, wait] of waits.entries()) {
      sources[index].dispatchEvent(new Event("error"));
      expect(open()).toHaveLength(0);
      vi.advanceTimersByTime(wait - 1);
      expect(sources).toHaveLength(index + 1);
      vi.advanceTimersByTime(1);
      expect(sources).toHaveLength(index + 2);
    }
    expect(new Set(states)).toEqual(new Set(["offline"]));
    sources.at(-1)!.say("ready");
    sources.at(-1)!.dispatchEvent(new Event("error"));
    vi.advanceTimersByTime(1_000);
    expect(open()).toHaveLength(1);
  });

  it("notices a connection that has gone silent", () => {
    live.use("ticker");
    vi.advanceTimersByTime(50);
    for (let n = 0; n < 5; n++) {
      vi.advanceTimersByTime(10_000);
      sources[0].say("ping");
    }
    expect(sources[0].isClosed).toBe(false);
    vi.advanceTimersByTime(25_000);
    expect(sources[0].isClosed).toBe(true);
    expect(states).toEqual(["offline"]);
  });

  it("pauses on a tab that stays hidden, and comes back with it", () => {
    live.use("ticker");
    vi.advanceTimersByTime(50);
    live.setHidden(true);
    vi.advanceTimersByTime(30_000 - 10_000);
    live.setHidden(false);
    expect(open()).toHaveLength(1);
    sources[0].say("ping");
    live.setHidden(true);
    for (let n = 0; n < 6; n++) {
      sources[0].say("ping");
      vi.advanceTimersByTime(10_000);
    }
    expect(open()).toHaveLength(0);
    vi.advanceTimersByTime(3_600_000);
    expect(open()).toHaveLength(0);
    live.setHidden(false);
    expect(open()).toHaveLength(1);
    // Old prices must not look live until the new stream has answered.
    expect(states).toEqual(["connecting"]);
    sources.at(-1)!.say("ready");
    expect(states).toEqual(["connecting", "connected"]);
  });

  it("leaves no timers behind", () => {
    live.use("ticker");
    vi.advanceTimersByTime(50);
    live.close();
    expect(vi.getTimerCount()).toBe(0);
  });
});

describe("live messages in the cache", () => {
  const channel = `account:${ACCOUNT.id}`;
  let cache: QueryClient;
  const orders = () => cache.getQueryData<{ id: string }[]>(keys.waitingOrders(ACCOUNT.id));
  const positions = () => cache.getQueryData<{ id: string }[]>(keys.openPositions(ACCOUNT.id));
  const apply = (type: string, data: unknown) =>
    applyMessage(cache, { channel, type, data } as LiveMessage);

  beforeEach(() => {
    cache = new QueryClient();
    apply("snapshot", { account: ACCOUNT, positions: [position()], orders: [order()] });
  });

  it("starts with the snapshot", () => {
    expect(cache.getQueryData(keys.account(ACCOUNT.id))).toEqual(ACCOUNT);
    expect(orders()).toHaveLength(1);
    expect(positions()).toHaveLength(1);
  });

  it("adds, changes and removes orders", () => {
    apply("order_updated", order({ id: "o2", status: "pending" }));
    expect(orders()!.map(({ id }) => id)).toEqual(["o2", "o1"]);
    apply("order_updated", order({ id: "o2", status: "partially_filled" }));
    expect(orders()![0]).toMatchObject({ status: "partially_filled" });
    for (const [id, status] of [
      ["o1", "filled"],
      ["o2", "cancelled"],
      ["o3", "rejected"],
    ] as const) {
      apply("order_updated", order({ id, status }));
    }
    expect(orders()).toEqual([]);
  });

  it("removes closed and liquidated positions", () => {
    apply("position_updated", position({ id: "p2" }));
    apply("position_updated", position({ status: "liquidated" }));
    expect(positions()!.map(({ id }) => id)).toEqual(["p2"]);
  });

  it("wins over an older answer that is still on its way", async () => {
    let answer: (rows: unknown[]) => void = () => {};
    const queryKey = keys.waitingOrders(ACCOUNT.id);
    const older = cache
      .fetchQuery({
        queryKey,
        queryFn: ({ signal }) =>
          new Promise<unknown[]>((resolve) => {
            answer = (rows) => !signal.aborted && resolve(rows);
          }),
      })
      .catch(() => undefined);
    apply("snapshot", { account: ACCOUNT, positions: [], orders: [order({ id: "new" })] });
    answer([]);
    await Promise.race([older, new Promise((done) => setTimeout(done, 20))]);
    expect(orders()!.map(({ id }) => id)).toEqual(["new"]);
  });

  it("ignores errors and unknown channels", () => {
    apply("error", { code: "not_found", message: "" });
    applyMessage(cache, { channel: "ticker", type: "error", data: { code: "x", message: "" } });
    applyMessage(cache, { channel: null, type: "subscribed", data: [] } as unknown as LiveMessage);
    expect(cache.getQueryData(keys.ticker)).toBeUndefined();
    expect(cache.getQueryData(keys.account(ACCOUNT.id))).toEqual(ACCOUNT);
  });
});
