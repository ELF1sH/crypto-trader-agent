// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { Toaster } from "sonner";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ConfirmProvider } from "@/components/confirm";
import { EMPTY_DRAFT, OrderTicket } from "@/components/trade/order-ticket";
import { instrumentQuery, keys } from "@/lib/api/queries";
import type { Account } from "@/lib/api/types";
import { LiveProvider } from "@/lib/live/provider";
import { ACCOUNT, BOOK, INSTRUMENT, order, position, TICKER } from "../samples";

/** Live messages can be sent through the last one. */
class FakeSource extends EventTarget {
  static last?: FakeSource;
  constructor() {
    super();
    FakeSource.last = this;
  }
  close() {}
  ready() {
    this.dispatchEvent(new Event("ready"));
  }
  say(data: unknown) {
    this.dispatchEvent(new MessageEvent("message", { data: JSON.stringify(data) }));
  }
}

const sent: { url: string; body: Record<string, unknown> }[] = [];
let answers: (() => Response)[] = [];
const accept = () =>
  Response.json(order({ type: "market", status: "pending", limit_price: null }), { status: 202 });

beforeEach(() => {
  sent.length = 0;
  FakeSource.last = undefined;
  answers = [];
  window.localStorage.clear();
  vi.stubGlobal("EventSource", FakeSource);
  vi.stubGlobal("fetch", async (request: Request) => {
    if (request.method === "GET") return Response.json({}, { status: 404 });
    sent.push({ url: new URL(request.url).pathname, body: await request.json() });
    return (answers.shift() ?? accept)();
  });
  // Pages are opened over plain http on the home network, where this does not exist.
  vi.stubGlobal("crypto", {
    getRandomValues: crypto.getRandomValues.bind(crypto),
    randomUUID: undefined,
  });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

async function show({
  account = ACCOUNT,
  status = "live",
  isPersonal = true,
  isConnected = true,
} = {}) {
  if (isPersonal) window.localStorage.setItem("dashboard.personal-account", account.id);
  const cache = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  cache.setQueryData(instrumentQuery.queryKey, [INSTRUMENT]);
  cache.setQueryData(keys.ticker, TICKER);
  cache.setQueryData(keys.orderBook, BOOK);
  cache.setQueryData(keys.status, { status, price_age_seconds: 0 });
  function Page() {
    const [draft, setDraft] = useState(EMPTY_DRAFT);
    return (
      <OrderTicket
        account={account as Account}
        positions={[position()]}
        color="#fff"
        draft={draft}
        onChange={(change) => setDraft((old) => ({ ...old, ...change }))}
      />
    );
  }
  render(
    <QueryClientProvider client={cache}>
      <LiveProvider>
        <ConfirmProvider>
          <Page />
        </ConfirmProvider>
      </LiveProvider>
      <Toaster />
    </QueryClientProvider>,
  );
  await waitFor(() => expect(FakeSource.last).toBeDefined());
  if (isConnected) act(() => FakeSource.last!.ready());
  return userEvent.setup();
}
const press = (name: string) => screen.getByRole("button", { name });
const field = (name: string) => screen.getByLabelText(name);

describe("the order form", () => {
  it("sends exactly what was typed, and shows the result", async () => {
    const user = await show();
    await user.type(field("Quantity"), "0.1");
    await user.clear(field("Leverage"));
    await user.type(field("Leverage"), "7");
    await user.click(press("Open long"));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0].url).toBe(`/api/v1/accounts/${ACCOUNT.id}/orders`);
    const { client_order_id: id, ...rest } = sent[0].body;
    expect(id).toMatch(/^[0-9a-f]{32}$/);
    expect(rest).toEqual({
      symbol: "BTCUSDT",
      position_side: "long",
      action: "open",
      type: "market",
      quantity: "0.1",
      leverage: 7,
    });
    const rejected = order({
      client_order_id: id as string,
      type: "market",
      limit_price: null,
      status: "rejected",
      reject_reason: "insufficient_balance",
    });
    const channel = `account:${ACCOUNT.id}`;
    await waitFor(() => {
      FakeSource.last!.say({ channel, type: "order_updated", data: rejected });
      expect(screen.getByText(/Rejected: open long 0.1 BTC/)).toBeTruthy();
    });
    expect(screen.getByText(/does not cover the margin and fees/)).toBeTruthy();
    expect((field("Quantity") as HTMLInputElement).value).toBe("");
  });

  it("starts at 1x, and keeps the chosen leverage for the next order", async () => {
    const user = await show();
    await user.type(field("Quantity"), "0.01");
    await user.click(press("Open long"));
    await waitFor(() => expect(sent).toHaveLength(1));
    await user.click(press("10x"));
    await user.type(field("Quantity"), "0.01");
    await user.click(press("Open long"));
    await waitFor(() => expect(sent).toHaveLength(2));
    expect(sent.map(({ body }) => body.leverage)).toEqual([1, 10]);
    expect((field("Leverage") as HTMLInputElement).value).toBe("10");
  });

  it("asks for a leverage only when opening", async () => {
    const user = await show();
    await user.clear(field("Leverage"));
    expect(screen.getByText("Enter a whole number from 1 to 20.")).toBeTruthy();
    await user.type(field("Quantity"), "0.01");
    await user.click(press("Open long"));
    expect(sent).toHaveLength(0);
    await user.click(press("Close"));
    expect(screen.queryByLabelText("Leverage")).toBeNull();
    await user.click(press("Close long"));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0].body).not.toHaveProperty("leverage");
  });

  it("repeats an order with the same ID when the answer is lost, so it is placed once", async () => {
    answers = [
      () => {
        throw new TypeError("connection lost");
      },
      () => Response.json({ error: { code: "api_unreachable", message: "x" } }, { status: 502 }),
      accept,
    ];
    const user = await show();
    await user.type(field("Quantity"), "0.01");
    await user.click(press("Open long"));
    await waitFor(() => expect(sent).toHaveLength(3), { timeout: 4_000 });
    expect(new Set(sent.map(({ body }) => body.client_order_id)).size).toBe(1);
  });

  it("does not repeat an order that was refused", async () => {
    answers = [
      () =>
        Response.json(
          { error: { code: "prices_stale", message: "No price for 14 seconds." } },
          { status: 503 },
        ),
    ];
    const user = await show();
    await user.type(field("Quantity"), "0.01");
    await user.click(press("Open long"));
    expect(await screen.findByText("No price for 14 seconds.")).toBeTruthy();
    await new Promise((done) => setTimeout(done, 700));
    expect(sent).toHaveLength(1);
    expect((field("Quantity") as HTMLInputElement).value).toBe("0.01");
  });

  it("asks first on an account that is not the personal one", async () => {
    const user = await show({ isPersonal: false });
    await user.type(field("Quantity"), "0.01");
    await user.click(press("Open long"));
    expect(await screen.findByText("Trade on Personal?")).toBeTruthy();
    expect(sent).toHaveLength(0);
    await user.click(press("Go back"));
    await waitFor(() => expect(screen.queryByText("Trade on Personal?")).toBeNull());
    expect(sent).toHaveLength(0);
    await user.click(press("Open long"));
    await user.click(await screen.findByRole("button", { name: "Yes, on Personal" }));
    await waitFor(() => expect(sent).toHaveLength(1));
  });

  it("sends nothing that is wrong, and says what is wrong", async () => {
    const user = await show();
    await user.click(press("Open long"));
    expect(screen.getByText("Enter a quantity in BTC.")).toBeTruthy();
    await user.click(press("Close"));
    await user.click(press("Stop-loss"));
    await user.type(field("Trigger price"), "101000");
    await user.type(field("Quantity"), "0.1");
    await user.click(press("Place stop-loss"));
    expect(screen.getByText(/must be below the last price/)).toBeTruthy();
    expect(sent).toHaveLength(0);
  });

  it.each([
    ["prices are stale", { status: "stale" }],
    ["the engine is catching up", { status: "recovering" }],
    ["the account is closed", { account: { ...ACCOUNT, status: "closed" as const } }],
  ])("takes no orders while %s", async (_name, options) => {
    await show(options);
    expect((press("Open long") as HTMLButtonElement).disabled).toBe(true);
  });

  it("takes no orders until the page is connected, and none after it has lost the exchange", async () => {
    await show({ isConnected: false });
    const button = press("Open long") as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    act(() => FakeSource.last!.ready());
    expect(button.disabled).toBe(false);
    act(() => void FakeSource.last!.dispatchEvent(new Event("error")));
    expect(button.disabled).toBe(true);
  });
});
