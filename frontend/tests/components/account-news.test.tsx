// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { Toaster } from "sonner";
import { afterEach, expect, it, vi } from "vitest";
import { useAccountNews } from "@/components/account/use-account-news";
import { LiveProvider, useChannel } from "@/lib/live/provider";
import { ACCOUNT, order } from "../samples";

let source: EventTarget & { close: () => void };
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function Page() {
  useChannel(`account:${ACCOUNT.id}`);
  useAccountNews(ACCOUNT.id);
  return null;
}

it("tells about liquidations and trades from an outage, on this account only", async () => {
  vi.stubGlobal(
    "EventSource",
    class extends EventTarget {
      constructor() {
        super();
        // eslint-disable-next-line @typescript-eslint/no-this-alias -- the test speaks through it
        source = this;
      }
      close() {}
    },
  );
  render(
    <QueryClientProvider client={new QueryClient()}>
      <LiveProvider>
        <Page />
      </LiveProvider>
      <Toaster />
    </QueryClientProvider>,
  );
  await waitFor(() => expect(source).toBeDefined());
  const say = (type: string, data: unknown, channel = `account:${ACCOUNT.id}`) =>
    source.dispatchEvent(
      new MessageEvent("message", { data: JSON.stringify({ channel, type, data }) }),
    );
  say("order_updated", order({ type: "liquidation", quantity: "9" }), "account:other");
  say("order_updated", order({ type: "market", status: "filled", quantity: "8" }));
  say("recovery_finished", []);
  say("order_updated", order({ type: "liquidation", status: "filled", position_side: "short" }));
  say("recovery_finished", [{ id: "1" }, { id: "2" }]);
  expect(await screen.findByText("The short position of 0.1 BTC was liquidated")).toBeTruthy();
  expect(await screen.findByText("2 trades were filled after an outage")).toBeTruthy();
  expect(document.querySelectorAll("[data-sonner-toast]")).toHaveLength(2);
});
