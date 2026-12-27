"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { errorText } from "./client";
import { keys } from "./queries";

/** A change to an account: shows the result, and reads everything about the account again. */
export function useChange<Input = void, Result = unknown>(
  accountId: string | null,
  change: (input: Input) => Promise<Result>,
  done: string,
) {
  const cache = useQueryClient();
  return useMutation({
    mutationFn: change,
    onSuccess: () => toast.success(done),
    onError: (error) => toast.error(errorText(error)),
    onSettled: () => {
      void cache.invalidateQueries({ queryKey: keys.accounts });
      if (accountId) void cache.invalidateQueries({ queryKey: keys.account(accountId) });
    },
  });
}
