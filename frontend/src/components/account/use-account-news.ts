"use client";

import { toast } from "sonner";
import { formatQuantity } from "@/lib/format";
import { useLiveMessages } from "@/lib/live/provider";

/** Tells about things that happened to the account on the screen without anybody asking for them. */
export function useAccountNews(accountId: string): void {
  useLiveMessages((message) => {
    if (message.channel !== `account:${accountId}`) return;
    if (message.type === "order_updated" && message.data.type === "liquidation") {
      const { position_side: side, quantity } = message.data;
      toast.error(`The ${side} position of ${formatQuantity(quantity)} BTC was liquidated`, {
        description: "The mark price reached its liquidation price, so its whole margin is lost.",
        duration: Infinity,
        closeButton: true,
      });
    }
    if (message.type === "recovery_finished" && message.data.length > 0) {
      const count = message.data.length;
      toast.info(`${count} ${count === 1 ? "trade was" : "trades were"} filled after an outage`, {
        description: "The engine checked the prices it had missed. See the trades of this account.",
        duration: Infinity,
        closeButton: true,
      });
    }
  });
}
