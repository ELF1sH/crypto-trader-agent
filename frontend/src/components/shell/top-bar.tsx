"use client";

import { cn } from "cn";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect } from "react";
import { formatClock, formatPrice } from "@/lib/format";
import { useExchangeStatus, useTicker, type ExchangeStatus } from "@/lib/live/hooks";
import { useNow } from "@/lib/use-now";

const PAGES = [
  { href: "/", label: "Market" },
  { href: "/trade", label: "Trade" },
  { href: "/accounts", label: "Accounts" },
  { href: "/data", label: "Data health" },
];

const STATUSES: Record<ExchangeStatus, { label: string; dot: string }> = {
  connecting: { label: "Connecting", dot: "bg-muted-foreground" },
  live: { label: "Live", dot: "bg-gain" },
  stale: { label: "Prices are stale", dot: "bg-warn" },
  recovering: { label: "Catching up after an outage", dot: "bg-warn" },
  offline: { label: "No connection to the exchange", dot: "bg-loss" },
};

export function TopBar() {
  const path = usePathname();
  return (
    <header className="bg-background sticky top-0 z-30 flex flex-wrap items-center gap-x-6 gap-y-1 border-b px-4 py-2">
      <nav aria-label="Pages" className="-ml-2 flex">
        {PAGES.map(({ href, label }) => {
          const isHere = href === "/" ? path === "/" : path.startsWith(href);
          return (
            <Link
              key={href}
              href={href}
              aria-current={isHere ? "page" : undefined}
              className={cn(
                "hover:text-foreground rounded-md px-2 py-1",
                isHere ? "bg-raised font-medium" : "text-muted-foreground",
              )}
            >
              {label}
            </Link>
          );
        })}
      </nav>
      <div className="ml-auto flex items-center gap-x-5">
        <Price />
        <Status />
        <Clock />
      </div>
    </header>
  );
}

function Price() {
  const ticker = useTicker();
  const path = usePathname();
  const price = ticker && formatPrice(ticker.last_price);
  useEffect(() => {
    document.title = price ? `${price} BTC` : "Trading dashboard";
  }, [price, path]);
  return (
    <span className="wide font-semibold" title="Last price of BTCUSDT">
      {price ? `BTC ${price}` : ""}
    </span>
  );
}

function Status() {
  const { label, dot } = STATUSES[useExchangeStatus()];
  return (
    <Link href="/data" className="flex items-center gap-2 text-sm hover:underline">
      <span className={cn("size-2 rounded-full", dot)} />
      <span role="status">{label}</span>
    </Link>
  );
}

function Clock() {
  const now = useNow();
  return (
    <span className="text-muted-foreground hidden min-w-24 text-right text-sm sm:inline">
      {now !== null && `${formatClock(now)} UTC`}
    </span>
  );
}
