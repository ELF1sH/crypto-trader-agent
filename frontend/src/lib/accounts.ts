"use client";

import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import { accountsQuery } from "./api/queries";
import type { Account } from "./api/types";
import { NO_SERIES, SERIES } from "./theme";
import { useStored } from "./use-stored";

/**
 * Every account keeps one color everywhere: its name, its line in a chart, and the edge of the
 * order form, so it is always clear whose money is at stake. Colors go to open accounts, oldest
 * first. There are only a few that stay easy to tell apart, so the rest are gray.
 */
export function accountColors(accounts: readonly Account[]): Map<string, string> {
  const open = accounts
    .filter(({ status }) => status === "active")
    .toSorted((a, b) => a.created_at.localeCompare(b.created_at) || a.id.localeCompare(b.id));
  return new Map(open.map(({ id }, index) => [id, SERIES[index] ?? NO_SERIES]));
}

export function useAccounts() {
  const { data, error, isPending } = useQuery(accountsQuery);
  const colors = useMemo(() => accountColors(data ?? []), [data]);
  return {
    accounts: data,
    error,
    isPending,
    colorOf: (id: string) => colors.get(id) ?? NO_SERIES,
  };
}

/**
 * The account of the person at the screen. This browser remembers it. Orders on any other account
 * need a confirmation, because they would mix into an agent's results.
 */
export function usePersonalAccount() {
  const [id, setId] = useStored("personal-account");
  return { personalId: id, setPersonalId: setId };
}
