"use client";

import { Empty } from "@/components/bits";
import { Button } from "@/components/ui/button";

export default function ErrorPage({ error, reset }: { error: Error; reset: () => void }) {
  return (
    <Empty>
      <p className="mb-1">This page stopped working.</p>
      <p className="mb-3 text-sm">{error.message}</p>
      <Button onClick={reset}>Load it again</Button>
    </Empty>
  );
}
