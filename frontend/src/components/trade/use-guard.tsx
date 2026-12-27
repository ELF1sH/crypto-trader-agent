"use client";

import { useCallback } from "react";
import { useConfirm } from "@/components/confirm";
import { usePersonalAccount } from "@/lib/accounts";
import type { Account } from "@/lib/api/types";

/**
 * Trading by hand on an agent's account mixes into the agent's results, so it needs a yes. On the
 * personal account it does not.
 */
export function useTradingGuard(account: Pick<Account, "id" | "name">) {
  const confirm = useConfirm();
  const { personalId } = usePersonalAccount();
  const isPersonal = personalId === account.id;
  return useCallback(
    async (what: string): Promise<boolean> =>
      isPersonal ||
      confirm({
        title: `Trade on ${account.name}?`,
        text: (
          <>
            <p>{what}</p>
            <p className="mt-2">
              This is not marked as your own account, so this will affect its results.
            </p>
          </>
        ),
        action: `Yes, on ${account.name}`,
      }),
    [account.name, confirm, isPersonal],
  );
}
