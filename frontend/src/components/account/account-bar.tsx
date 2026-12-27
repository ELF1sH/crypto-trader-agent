"use client";

import { useRouter } from "next/navigation";
import { AccountName, Change } from "@/components/bits";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useAccounts, usePersonalAccount } from "@/lib/accounts";
import type { Account, Position } from "@/lib/api/types";
import { formatMoney } from "@/lib/format";
import { useTicker } from "@/lib/live/hooks";
import { atMarkPrice } from "@/lib/trading/formulas";
import type { ReactNode } from "react";

/** Which account this is, how it is doing, and the way to another one. */
export function AccountBar({
  account,
  positions,
  base,
  actions,
}: {
  account: Account;
  positions: readonly Position[] | undefined;
  /** The page to stay on when another account is chosen. */
  base: "/trade" | "/accounts";
  actions?: ReactNode;
}) {
  const router = useRouter();
  const { accounts = [], colorOf } = useAccounts();
  const { personalId } = usePersonalAccount();
  const mark = useTicker()?.mark_price;
  const { equity, unrealized, totalReturn } = atMarkPrice(
    account,
    positions ?? [],
    positions ? mark : undefined,
  );
  const listed = accounts.filter(({ id, status }) => status === "active" || id === account.id);
  const items = Object.fromEntries(listed.map(({ id, name }) => [id, name]));

  return (
    <div className="bg-card flex flex-wrap items-center gap-x-8 gap-y-3 px-4 py-3">
      <Select
        items={items}
        value={account.id}
        onValueChange={(id) => id && router.push(`${base}/${id}`)}
      >
        <SelectTrigger aria-label="Account" className="min-w-48 text-base font-semibold">
          <SelectValue>
            <AccountName name={account.name} color={colorOf(account.id)} />
          </SelectValue>
        </SelectTrigger>
        <SelectContent alignItemWithTrigger={false} align="start">
          {listed.map(({ id, name }) => (
            <SelectItem key={id} value={id}>
              <AccountName name={name} color={colorOf(id)} />
              {id === personalId && <span className="text-muted-foreground">Yours</span>}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      <dl className="[&_dt]:text-muted-foreground flex flex-wrap items-end gap-x-8 gap-y-2 [&_dt]:text-xs">
        <div>
          <dt>Equity, USDT</dt>
          <dd className="wide text-xl leading-6 font-semibold">{formatMoney(equity)}</dd>
        </div>
        <div>
          <dt>Return</dt>
          <dd className="font-medium">
            <Change value={totalReturn} as="percent" />
          </dd>
        </div>
        <div>
          <dt>Unrealized profit</dt>
          <dd className="font-medium">
            <Change value={unrealized} />
          </dd>
        </div>
        <div>
          <dt>Free balance</dt>
          <dd className="font-medium">{formatMoney(account.free_balance)}</dd>
        </div>
        <div>
          <dt>Margin in use</dt>
          <dd className="font-medium">{formatMoney(account.margin_in_use)}</dd>
        </div>
        <div>
          <dt>Reserved for orders</dt>
          <dd className="font-medium">{formatMoney(account.reserved_margin)}</dd>
        </div>
      </dl>
      <div className="ml-auto flex gap-2">{actions}</div>
    </div>
  );
}
