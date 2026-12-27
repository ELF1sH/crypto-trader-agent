import { TradeView } from "@/components/trade/trade-view";

export default async function TradePage({ params }: { params: Promise<{ accountId: string }> }) {
  const { accountId } = await params;
  // The key starts the order form empty for every account.
  return <TradeView key={accountId} accountId={accountId} />;
}
