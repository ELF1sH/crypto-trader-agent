"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { CreateAccount } from "@/components/account/create-account";
import { Empty } from "@/components/bits";
import { useAccounts, usePersonalAccount } from "@/lib/accounts";
import { errorText } from "@/lib/api/client";

/** Goes on to your own account, or the first one. */
export function TradeStart() {
  const router = useRouter();
  const { accounts, error } = useAccounts();
  const { personalId } = usePersonalAccount();
  const open = accounts?.filter(({ status }) => status === "active");
  const next = open?.find(({ id }) => id === personalId) ?? open?.[0];
  useEffect(() => {
    if (next) router.replace(`/trade/${next.id}`);
  }, [next, router]);

  if (!open) return <Empty>{error ? errorText(error) : "Loading accounts"}</Empty>;
  if (next) return null;
  return (
    <Empty>
      <p className="mb-3">Trading needs an account. Create one with fake money to start.</p>
      <CreateAccount />
    </Empty>
  );
}
