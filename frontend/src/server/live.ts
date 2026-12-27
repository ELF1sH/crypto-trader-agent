import "server-only";
import WebSocket from "ws";
import type { Settings } from "./settings";

const CHANNEL = /^(ticker|order_book|status|candles:(1m|5m|15m|1h|4h|1d)|account:[0-9a-f-]{36})$/;
const MOST_CHANNELS = 50;
const HEARTBEAT_MS = 10_000;
const FULL_BYTES = 256 * 1024;
const TOO_SLOW_BYTES = 4 * 1024 * 1024;

export function readChannels(text: string | null): string[] | null {
  const channels = [...new Set((text ?? "").split(",").filter(Boolean))];
  const isValid = channels.length > 0 && channels.length <= MOST_CHANNELS;
  return isValid && channels.every((channel) => CHANNEL.test(channel)) ? channels : null;
}

/**
 * One WebSocket to the API for each open page, passed on as Server-Sent Events. Browsers get the
 * API's messages unchanged, plus a `ping` event that tells them the stream still works. When the
 * API goes away the stream ends, and the browser connects again.
 */
export function streamLive(
  channels: readonly string[],
  signal: AbortSignal,
  settings: Pick<Settings, "apiUrl" | "adminKey">,
): Response {
  const encoder = new TextEncoder();
  let stop = () => {};

  const stream = new ReadableStream<Uint8Array>(
    {
      start(controller) {
        const socket = new WebSocket(`${settings.apiUrl.replace(/^http/, "ws")}/api/v1/ws`, {
          headers: { "X-API-Key": settings.adminKey },
          handshakeTimeout: 5_000,
        });
        let isOpen = true;
        let isAnswering = true;

        const write = (text: string) => {
          if (isOpen) controller.enqueue(encoder.encode(text));
        };
        stop = () => {
          if (!isOpen) return;
          isOpen = false;
          clearInterval(heartbeat);
          signal.removeEventListener("abort", stop);
          socket.terminate();
          try {
            controller.close();
          } catch {
            // The browser closed the stream first.
          }
        };
        const heartbeat = setInterval(() => {
          if (!isAnswering) return stop();
          if (socket.readyState !== WebSocket.OPEN) return;
          isAnswering = false;
          socket.ping();
          write("event: ping\ndata: {}\n\n");
        }, HEARTBEAT_MS);

        socket.on("open", () => {
          socket.send(JSON.stringify({ action: "subscribe", channels }));
          write("event: ready\ndata: {}\n\n");
        });
        socket.on("pong", () => (isAnswering = true));
        socket.on("message", (data) => {
          const text = data.toString();
          const space = controller.desiredSize ?? 0;
          // A slow browser misses old prices, but never an account message.
          if (space <= 0 && isPrice(text)) return;
          if (space < -TOO_SLOW_BYTES) return stop();
          write(`data: ${text}\n\n`);
        });
        socket.on("error", () => stop());
        socket.on("close", () => stop());
        signal.addEventListener("abort", stop);
        if (signal.aborted) stop();
      },
      cancel: () => stop(),
    },
    new ByteLengthQueuingStrategy({ highWaterMark: FULL_BYTES }),
  );

  return new Response(stream, {
    headers: {
      "Content-Type": "text/event-stream; charset=utf-8",
      // no-transform also stops compression, which would hold messages back.
      "Cache-Control": "no-store, no-transform",
      "X-Accel-Buffering": "no",
    },
  });
}

function isPrice(text: string): boolean {
  const { type } = JSON.parse(text) as { type: string };
  return type === "ticker" || type === "order_book";
}
