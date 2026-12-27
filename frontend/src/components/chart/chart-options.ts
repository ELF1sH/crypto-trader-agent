import { ColorType, CrosshairMode, type DeepPartial, type ChartOptions } from "lightweight-charts";
import { formatDateTime, formatDay } from "@/lib/format";
import { COLORS } from "@/lib/theme";

export const chartOptions: DeepPartial<ChartOptions> = {
  autoSize: true,
  layout: {
    background: { type: ColorType.Solid, color: COLORS.surface },
    textColor: COLORS.text,
    fontFamily: '"Archivo Variable", system-ui, sans-serif',
    fontSize: 11,
    panes: { separatorColor: COLORS.grid, separatorHoverColor: COLORS.axis },
  },
  grid: { vertLines: { color: COLORS.grid }, horzLines: { color: COLORS.grid } },
  crosshair: { mode: CrosshairMode.Normal },
  rightPriceScale: { borderVisible: false },
  timeScale: { borderVisible: false, timeVisible: true, secondsVisible: false, rightOffset: 6 },
  localization: {
    timeFormatter: (time: unknown) => {
      const milliseconds = Number(time) * 1000;
      const isWholeDay = milliseconds % 86_400_000 === 0;
      return isWholeDay ? formatDay(milliseconds) : formatDateTime(milliseconds);
    },
  },
};
