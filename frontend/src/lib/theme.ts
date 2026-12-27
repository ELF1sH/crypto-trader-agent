/** Colors for canvas charts. The same values as in app/globals.css. */
export const COLORS = {
  surface: "#1d2129",
  grid: "#282d38",
  axis: "#414959",
  text: "#9ba3b2",
  ink: "#e9ebef",
  gain: "#2aa7a0",
  loss: "#e8544f",
  warn: "#fbb315",
} as const;

/**
 * Colors that tell things apart: accounts, and lines in a chart. Neighbours stay distinct for
 * color-blind people on the dark surface, so keep the order.
 */
export const SERIES = ["#338ced", "#e76624", "#9887ef", "#d28e05", "#e24d8b", "#0aac23"] as const;
export const NO_SERIES = "#7c8595";
