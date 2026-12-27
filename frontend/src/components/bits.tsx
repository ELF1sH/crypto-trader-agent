import { cn } from "cn";
import { Decimal, type Amount } from "@/lib/decimal";
import { formatMoney, formatPercent } from "@/lib/format";
import type { PositionSide } from "@/lib/api/types";
import type { ReactNode } from "react";

/** Small pieces that many pages share. */

const tone = (value: Decimal) =>
  value.isZero() ? "" : value.isNegative() ? "text-loss-text" : "text-gain-text";

/** An amount that was won or lost. The sign carries the meaning, the color only helps. */
export function Change({ value, as = "money" }: { value: Amount; as?: "money" | "percent" }) {
  // Rounded first, so that nothing looks won or lost when it is shown as zero.
  const amount = new Decimal(value).toDecimalPlaces(as === "money" ? 2 : 4, Decimal.ROUND_HALF_UP);
  const text = as === "money" ? formatMoney(amount, true) : formatPercent(amount, { signed: true });
  return <span className={tone(amount)}>{text}</span>;
}

export function Side({ side }: { side: PositionSide }) {
  return (
    <span className={cn("font-medium", side === "long" ? "text-gain-text" : "text-loss-text")}>
      {side === "long" ? "Long" : "Short"}
    </span>
  );
}

export function AccountName({
  name,
  color,
  className,
}: {
  name: string;
  color: string;
  className?: string;
}) {
  return (
    <span className={cn("inline-flex min-w-0 items-center gap-2", className)}>
      <span className="h-[1em] w-1 shrink-0 rounded-full" style={{ background: color }} />
      <span className="truncate">{name}</span>
    </span>
  );
}

export function Stat({
  label,
  children,
  hint,
  className,
}: {
  label: string;
  children: ReactNode;
  hint?: ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("min-w-0", className)}>
      <dt className="text-muted-foreground truncate text-xs">{label}</dt>
      <dd className="mt-0.5 truncate font-medium">{children}</dd>
      {hint !== undefined && <dd className="text-muted-foreground truncate text-xs">{hint}</dd>}
    </div>
  );
}

export function Panel({
  title,
  actions,
  children,
  className,
}: {
  title?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={cn("bg-card min-w-0", className)}>
      {(title !== undefined || actions !== undefined) && (
        <header className="flex min-h-10 flex-wrap items-center justify-between gap-x-4 gap-y-1 px-3 pt-2">
          {title !== undefined && <h2 className="text-sm">{title}</h2>}
          {actions}
        </header>
      )}
      {children}
    </section>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="text-muted-foreground px-3 py-8 text-center">{children}</div>;
}

export function Notice({
  children,
  tone = "warn",
}: {
  children: ReactNode;
  tone?: "warn" | "loss";
}) {
  return (
    <div
      role="status"
      className={cn(
        "bg-raised border-l-2 px-3 py-2 text-sm",
        tone === "warn" ? "border-warn" : "border-loss",
      )}
    >
      {children}
    </div>
  );
}
