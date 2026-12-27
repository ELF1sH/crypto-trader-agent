"use client";

import { SlidersHorizontal } from "lucide-react";
import dynamic from "next/dynamic";
import { useMemo } from "react";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { INTERVALS, type Interval } from "@/lib/api/types";
import { useStored } from "@/lib/use-stored";
import { Choice } from "../choice";
import { INDICATORS } from "./indicators";
import type { Level } from "./price-chart";

const PriceChart = dynamic(() => import("./price-chart"), { ssr: false });

const isInterval = (value: string | null): value is Interval =>
  INTERVALS.some((interval) => interval === value);

/** The BTC chart with its interval and indicators, which this browser remembers. */
export function ChartPanel({
  levels,
  className,
}: {
  levels?: readonly Level[];
  className: string;
}) {
  const [savedInterval, saveInterval] = useStored("chart-interval");
  const [savedIndicators, saveIndicators] = useStored("chart-indicators");
  const interval = isInterval(savedInterval) ? savedInterval : "15m";
  const indicators = useMemo(
    () => (savedIndicators ?? "ema_20,ema_50").split(",").filter(Boolean),
    [savedIndicators],
  );
  const toggle = (name: string, isOn: boolean) =>
    saveIndicators(
      INDICATORS.map((indicator) => indicator.name)
        .filter((one) => (one === name ? isOn : indicators.includes(one)))
        .join(","),
    );

  return (
    <section aria-label="BTC price" className={`bg-card flex min-w-0 flex-col ${className}`}>
      <header className="flex flex-wrap items-center gap-2 px-3 py-2">
        <Choice
          label="Candle length"
          options={INTERVALS.map((value) => ({ value, label: value }))}
          value={interval}
          onChange={saveInterval}
        />
        <DropdownMenu>
          <DropdownMenuTrigger render={<Button variant="ghost" size="sm" />}>
            <SlidersHorizontal />
            Indicators
          </DropdownMenuTrigger>
          <DropdownMenuContent className="w-52">
            {INDICATORS.map(({ name, label }) => (
              <DropdownMenuCheckboxItem
                key={name}
                checked={indicators.includes(name)}
                closeOnClick={false}
                onCheckedChange={(isOn) => toggle(name, isOn)}
              >
                {label}
              </DropdownMenuCheckboxItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
      </header>
      <div className="min-h-0 flex-1">
        <PriceChart interval={interval} indicators={indicators} levels={levels} />
      </div>
    </section>
  );
}
