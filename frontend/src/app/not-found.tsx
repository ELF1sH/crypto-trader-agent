import Link from "next/link";
import { Empty } from "@/components/bits";

export default function NotFound() {
  return (
    <Empty>
      <p>There is no such page.</p>
      <Link href="/" className="mt-2 inline-block underline underline-offset-4">
        Go to the market
      </Link>
    </Empty>
  );
}
