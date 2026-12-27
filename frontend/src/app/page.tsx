import { ChartPanel } from "@/components/chart/chart-panel";
import { MarketHistory } from "@/components/market/market-history";
import { MarketStats } from "@/components/market/market-stats";
import { OrderBook } from "@/components/market/order-book";

export default function MarketPage() {
  return (
    <div className="grid gap-px">
      <h1 className="sr-only">Market</h1>
      <MarketStats />
      <div className="grid gap-px lg:grid-cols-[1fr_17rem]">
        <ChartPanel className="h-[60vh] min-h-96 lg:h-auto" />
        <OrderBook rows={14} />
      </div>
      <MarketHistory />
    </div>
  );
}
