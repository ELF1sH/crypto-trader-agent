"use client";

import { useQuery } from "@tanstack/react-query";
import { cn } from "cn";
import { useId, useMemo, useState, type FormEvent, type ReactNode } from "react";
import { AccountName, Change, Notice } from "@/components/bits";
import { Choice } from "@/components/choice";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { instrumentQuery } from "@/lib/api/queries";
import type { Account, Position } from "@/lib/api/types";
import { formatMoney, formatPrice } from "@/lib/format";
import { useExchangeStatus, useOrderBook, useTicker } from "@/lib/live/hooks";
import {
  needsPrice,
  quantityForShare,
  reviewDraft,
  TYPES,
  type Draft,
  type Estimate,
} from "@/lib/trading/ticket";
import { describeOrder, usePlaceOrder } from "@/lib/trading/use-place-order";
import { ORDER_TYPES } from "@/lib/words";
import { useTradingGuard } from "./use-guard";

interface Props {
  account: Account;
  positions: readonly Position[];
  color: string;
  draft: Draft;
  onChange: (change: Partial<Draft>) => void;
}

export const EMPTY_DRAFT: Draft = {
  side: "long",
  action: "open",
  type: "market",
  quantity: "",
  // The safest one, so nobody trades with a leverage they did not choose.
  leverage: "1",
  price: "",
};

const SHARES = [0.1, 0.25, 0.5, 1];
const LEVERAGES = [1, 5, 10, 20];
const SIDES = [
  {
    value: "long",
    label: "Long",
    className: "aria-pressed:bg-gain/25 aria-pressed:text-gain-text",
  },
  {
    value: "short",
    label: "Short",
    className: "aria-pressed:bg-loss/25 aria-pressed:text-loss-text",
  },
] as const;
const ACTIONS = [
  { value: "open", label: "Open" },
  { value: "close", label: "Close" },
] as const;

export function OrderTicket({ account, positions, color, draft, onChange }: Props) {
  const { data: instrument } = useQuery(instrumentQuery);
  const ticker = useTicker();
  const book = useOrderBook();
  const status = useExchangeStatus();
  const guard = useTradingGuard(account);
  const { place, isSending } = usePlaceOrder(account.id);
  const [wasTried, setWasTried] = useState(false);
  const id = useId();

  const situation = useMemo(
    () =>
      instrument && ticker && book
        ? { account, positions, instrument, lastPrice: ticker.last_price, book }
        : null,
    [account, positions, instrument, ticker, book],
  );
  const review = useMemo(() => situation && reviewDraft(draft, situation), [draft, situation]);
  const isClosed = account.status === "closed";
  const isLive = status === "live";

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setWasTried(true);
    const order = review?.order;
    if (!order || isSending) return;
    if (!(await guard(`This will ${describeOrder(order)}.`))) return;
    if (await place(order)) {
      setWasTried(false);
      onChange({ quantity: "" });
    }
  };

  // Empty fields are not called wrong before the first try.
  const quantityError = (wasTried || draft.quantity !== "") && review?.errors.quantity;
  const priceError = (wasTried || draft.price !== "") && review?.errors.price;
  const leverageError = review?.errors.leverage;
  const priceLabel = draft.type === "limit" ? "Limit price" : "Trigger price";

  return (
    <form
      onSubmit={submit}
      noValidate
      aria-label={`Order on ${account.name}`}
      className="bg-card flex flex-col gap-3 border-t-3 p-3"
      style={{ borderTopColor: color }}
    >
      <h2 className="text-sm">
        <AccountName name={account.name} color={color} />
      </h2>
      <Choice
        label="Direction"
        options={SIDES}
        value={draft.side}
        onChange={(side) => onChange({ side })}
        className="w-full"
      />
      <Choice
        label="Open or close"
        options={ACTIONS}
        value={draft.action}
        onChange={(action) =>
          onChange({
            action,
            type: TYPES[action].includes(draft.type) ? draft.type : "market",
          })
        }
        className="w-full"
      />
      <Choice
        label="Order type"
        options={TYPES[draft.action].map((value) => ({ value, label: ORDER_TYPES[value] }))}
        value={draft.type}
        onChange={(type) => onChange({ type })}
        className="narrow w-full"
      />

      {needsPrice(draft.type) && (
        <NumberField
          id={`${id}-price`}
          label={priceLabel}
          unit="USDT"
          value={draft.price}
          error={priceError || undefined}
          onChange={(price) => onChange({ price })}
          action={
            ticker && (
              <button
                type="button"
                className="text-muted-foreground text-xs underline-offset-2 hover:underline"
                onClick={() => onChange({ price: ticker.last_price })}
              >
                Use last price
              </button>
            )
          }
        />
      )}
      {draft.action === "open" && (
        <>
          <NumberField
            id={`${id}-leverage`}
            label="Leverage"
            unit="x"
            value={draft.leverage}
            error={leverageError}
            onChange={(leverage) => onChange({ leverage })}
          />
          <div className="grid grid-cols-4 gap-1.5">
            {LEVERAGES.filter((leverage) => leverage <= (instrument?.max_leverage ?? 0)).map(
              (leverage) => (
                <Button
                  key={leverage}
                  type="button"
                  variant="secondary"
                  size="xs"
                  onClick={() => onChange({ leverage: String(leverage) })}
                >
                  {leverage}x
                </Button>
              ),
            )}
          </div>
        </>
      )}
      <NumberField
        id={`${id}-quantity`}
        label="Quantity"
        unit="BTC"
        value={draft.quantity}
        error={quantityError || undefined}
        onChange={(quantity) => onChange({ quantity })}
      />
      <div className="grid grid-cols-4 gap-1.5">
        {SHARES.map((share) => (
          <Button
            key={share}
            type="button"
            variant="secondary"
            size="xs"
            disabled={!situation}
            title={
              draft.action === "open"
                ? `Use ${share * 100}% of the free balance`
                : `Close ${share * 100}% of the position`
            }
            onClick={() =>
              situation && onChange({ quantity: quantityForShare(draft, share, situation) })
            }
          >
            {share === 1 ? "Max" : `${share * 100}%`}
          </Button>
        ))}
      </div>

      {review?.errors.order && <Notice>{review.errors.order}</Notice>}
      <Summary account={account} estimate={review?.estimate ?? null} draft={draft} />
      {isClosed && <Notice>This account is closed.</Notice>}
      {!isClosed && !isLive && <Notice>New orders are accepted again once prices are live.</Notice>}

      <Button
        type="submit"
        size="lg"
        disabled={isSending || isClosed || !isLive || !situation}
        className={cn(
          "wide text-background font-semibold",
          draft.side === "long" ? "bg-gain hover:bg-gain/85" : "bg-loss hover:bg-loss/85",
        )}
      >
        {submitLabel(draft)}
      </Button>
    </form>
  );
}

function submitLabel({ side, action, type }: Draft): string {
  if (type === "market") return `${action === "open" ? "Open" : "Close"} ${side}`;
  return `Place ${ORDER_TYPES[type].toLowerCase()}${type === "limit" ? " order" : ""}`;
}

function NumberField({
  id,
  label,
  unit,
  value,
  error,
  onChange,
  action,
}: {
  id: string;
  label: string;
  unit: string;
  value: string;
  error?: string;
  onChange: (value: string) => void;
  action?: ReactNode;
}) {
  return (
    <div>
      <div className="mb-1 flex items-baseline justify-between">
        <label htmlFor={id} className="text-sm">
          {label}
        </label>
        {action}
      </div>
      <div className="relative">
        <Input
          id={id}
          value={value}
          inputMode="decimal"
          autoComplete="off"
          placeholder="0"
          aria-invalid={error !== undefined}
          aria-describedby={error ? `${id}-error` : undefined}
          onChange={(event) => onChange(event.target.value)}
          className="pr-14"
        />
        <span className="text-muted-foreground pointer-events-none absolute inset-y-0 right-3 flex items-center text-sm">
          {unit}
        </span>
      </div>
      {error && (
        <p id={`${id}-error`} className="text-loss-text mt-1 text-xs">
          {error}
        </p>
      )}
    </div>
  );
}

function Summary({
  account,
  estimate,
  draft,
}: {
  account: Account;
  estimate: Estimate | null;
  draft: Draft;
}) {
  const isOpening = draft.action === "open";
  const show = (value: ReactNode) => (estimate ? value : "–");
  return (
    <div className="text-sm">
      <dl className="[&_dt]:text-muted-foreground grid grid-cols-[1fr_auto] gap-y-1">
        {isOpening && (
          <>
            <dt>Free balance</dt>
            <dd className="text-right">{formatMoney(account.free_balance)}</dd>
          </>
        )}
        <dt>Average price, about</dt>
        <dd className="text-right">{show(estimate && formatPrice(estimate.price))}</dd>
        <dt>Order value</dt>
        <dd className="text-right">{show(estimate && formatMoney(estimate.value))}</dd>
        {isOpening ? (
          <>
            <dt>Margin</dt>
            <dd className="text-right">{show(estimate?.margin && formatMoney(estimate.margin))}</dd>
          </>
        ) : (
          <>
            <dt>Profit before the fee</dt>
            <dd className="text-right">
              {show(estimate?.profit && <Change value={estimate.profit} />)}
            </dd>
          </>
        )}
        <dt>Fee</dt>
        <dd className="text-right">{show(estimate && formatMoney(estimate.fee))}</dd>
        {isOpening && (
          <>
            <dt>Liquidation price, about</dt>
            <dd className="text-right">
              {show(
                estimate?.liquidation &&
                  (estimate.liquidation.isZero() ? "None" : formatPrice(estimate.liquidation)),
              )}
            </dd>
          </>
        )}
      </dl>
      {estimate?.notes.map((note) => (
        <p key={note} className="text-muted-foreground mt-2 text-xs">
          {note}
        </p>
      ))}
    </div>
  );
}
