"use client";

import { useQuery } from "@tanstack/react-query";
import { Change, Stat } from "@/components/bits";
import { dayCandlesQuery, fearGreedQuery, fundingQuery, metricsQuery } from "@/lib/api/queries";
import { Decimal } from "@/lib/decimal";
import {
  formatCompact,
  formatDuration,
  formatNumber,
  formatPercent,
  formatPrice,
} from "@/lib/format";
import { useTicker } from "@/lib/live/hooks";
import { useNow } from "@/lib/use-now";

const DAY_ROWS = 288;

/** The market right now. A dash means that the exchange has no such value yet. */
export function MarketStats() {
  const ticker = useTicker();
  const { data: candles } = useQuery(dayCandlesQuery);
  const { data: metrics } = useQuery(metricsQuery(DAY_ROWS + 1));
  const { data: funding } = useQuery(fundingQuery);
  const { data: moods } = useQuery(fearGreedQuery);

  const last = ticker && new Decimal(ticker.last_price);
  const highs = candles?.map(({ high }) => high) ?? [];
  const lows = candles?.map(({ low }) => low) ?? [];
  const newest = metrics?.findLast(({ open_interest }) => open_interest !== null);
  const before = metrics?.find(({ open_interest }) => open_interest !== null);
  const interest = newest?.open_interest && before?.open_interest && newest !== before;
  const crowd = metrics?.findLast(({ all_account_ratio }) => all_account_ratio !== null);
  const flow = metrics?.findLast(({ taker_volume_ratio }) => taker_volume_ratio !== null);
  const rate = funding?.at(-1);
  const mood = moods?.at(-1);

  return (
    <dl className="bg-card grid grid-cols-2 gap-x-6 gap-y-4 px-4 py-3 sm:grid-cols-4 xl:grid-cols-8">
      <div className="col-span-2 sm:col-span-4 xl:col-span-2">
        <dt className="sr-only">Last price</dt>
        <dd className="wide text-3xl leading-9 font-semibold">{last ? formatPrice(last) : "–"}</dd>
        <dd className="text-sm">
          {last && candles?.length ? (
            <>
              <Change value={last.div(candles[0].open).sub(1)} as="percent" /> in 24 hours
            </>
          ) : (
            "BTC in USDT"
          )}
        </dd>
      </div>
      <Stat label="Mark price" hint="Decides liquidations">
        {ticker ? formatPrice(ticker.mark_price) : "–"}
      </Stat>
      <Stat
        label="24-hour range"
        hint={
          candles &&
          `${formatCompact(candles.reduce((sum, { quote_volume }) => sum.add(quote_volume ?? 0), new Decimal(0)))} USDT traded`
        }
      >
        {last && candles?.length
          ? `${formatPrice(Decimal.min(last, ...lows))} – ${formatPrice(Decimal.max(last, ...highs))}`
          : "–"}
      </Stat>
      <Stat
        label="Last funding rate"
        hint={<NextFunding times={funding?.map((r) => r.funding_time)} />}
      >
        {rate ? formatPercent(rate.rate, { digits: 4, signed: true }) : "–"}
      </Stat>
      <Stat
        label="Open interest"
        hint={
          interest ? (
            <>
              <Change
                value={new Decimal(newest.open_interest!).div(before.open_interest!).sub(1)}
                as="percent"
              />{" "}
              in 24 hours
            </>
          ) : undefined
        }
      >
        {newest?.open_interest ? `${formatNumber(newest.open_interest, { digits: 0 })} BTC` : "–"}
      </Stat>
      <Stat
        label="Longs per short"
        hint={flow?.taker_volume_ratio && `${formatNumber(flow.taker_volume_ratio)} buys per sell`}
      >
        {crowd?.all_account_ratio ? formatNumber(crowd.all_account_ratio) : "–"}
      </Stat>
      <Stat label="Fear & Greed" hint={mood?.classification}>
        {mood ? `${mood.value} of 100` : "–"}
      </Stat>
    </dl>
  );
}

/** Binance does not announce the next time, so it is expected one interval after the last one. */
function NextFunding({ times }: { times: string[] | undefined }) {
  const now = useNow();
  if (!times || times.length < 2 || now === null) return "";
  const [before, last] = times.slice(-2).map((time) => Date.parse(time));
  const step = last - before;
  const next = last + step * Math.max(1, Math.ceil((now - last) / step));
  return `Next in ${formatDuration((next - now) / 1000)}`;
}
