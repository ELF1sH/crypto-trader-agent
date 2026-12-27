import Link from "next/link";
import { Empty } from "@/components/bits";
import { ApiError, errorText } from "@/lib/api/client";

/** In place of an account that is still loading, or cannot be shown. */
export function MissingAccount({ error }: { error: Error | null }) {
  if (!error) return <Empty>Loading the account</Empty>;
  const isUnknown = error instanceof ApiError && (error.status === 404 || error.status === 422);
  return (
    <Empty>
      <p>{isUnknown ? "There is no such account." : errorText(error)}</p>
      <Link href="/accounts" className="mt-2 inline-block underline underline-offset-4">
        See all accounts
      </Link>
    </Empty>
  );
}
