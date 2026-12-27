"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { Toaster } from "sonner";
import { ConfirmProvider } from "@/components/confirm";
import { TooltipProvider } from "@/components/ui/tooltip";
import { ApiError } from "@/lib/api/client";
import { LiveProvider } from "@/lib/live/provider";

const isTemporary = (error: unknown) =>
  !(error instanceof ApiError) || error.status === 0 || error.status === 502;

export function Providers({ children }: { children: ReactNode }) {
  const [cache] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 5_000,
            refetchOnWindowFocus: false,
            retry: (count, error) => isTemporary(error) && count < 3,
          },
          // Changes are never repeated on their own. Orders have their own safe way to retry.
          mutations: { retry: false },
        },
      }),
  );
  return (
    <QueryClientProvider client={cache}>
      <LiveProvider>
        <TooltipProvider>
          <ConfirmProvider>{children}</ConfirmProvider>
        </TooltipProvider>
      </LiveProvider>
      <Toaster
        theme="dark"
        position="bottom-center"
        toastOptions={{ style: { background: "var(--popover)", borderColor: "var(--input)" } }}
      />
    </QueryClientProvider>
  );
}
