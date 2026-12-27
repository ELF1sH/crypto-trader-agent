import type { LiveMessage } from "./messages";

export type LiveState = "connecting" | "connected" | "offline";

const FIRST_RETRY_MS = 1_000;
const LONGEST_RETRY_MS = 10_000;
/** The server sends a ping every 10 seconds, so a longer silence means a dead connection. */
const LONGEST_SILENCE_MS = 25_000;
const HIDDEN_MS = 60_000;

interface Handlers {
  onMessage: (message: LiveMessage) => void;
  onState: (state: LiveState) => void;
}

/**
 * The page's one stream of live updates. Components ask for channels and give them back, and the
 * stream is opened again whenever the set changes or the connection breaks.
 *
 * It pauses on a tab that has been hidden for a minute: browsers allow only six connections to one
 * address, so forgotten tabs would block every other one.
 */
export class LiveConnection {
  private readonly users = new Map<string, number>();
  private source: EventSource | null = null;
  private openChannels = "";
  private retryMs = FIRST_RETRY_MS;
  private isHidden = false;
  private syncTimer?: ReturnType<typeof setTimeout>;
  private retryTimer?: ReturnType<typeof setTimeout>;
  private silenceTimer?: ReturnType<typeof setTimeout>;
  private hiddenTimer?: ReturnType<typeof setTimeout>;

  constructor(
    private readonly handlers: Handlers,
    private readonly connect = (url: string) => new EventSource(url),
  ) {}

  /** Returns the function that gives the channel back. */
  use(channel: string): () => void {
    this.users.set(channel, (this.users.get(channel) ?? 0) + 1);
    this.syncSoon();
    let isUsed = true;
    return () => {
      if (!isUsed) return;
      isUsed = false;
      const left = (this.users.get(channel) ?? 1) - 1;
      if (left > 0) this.users.set(channel, left);
      else this.users.delete(channel);
      this.syncSoon();
    };
  }

  setHidden(isHidden: boolean): void {
    clearTimeout(this.hiddenTimer);
    if (isHidden) {
      this.hiddenTimer = setTimeout(() => {
        this.isHidden = true;
        this.close();
        // When the tab is shown again, its prices are old until the stream is back.
        this.handlers.onState("connecting");
      }, HIDDEN_MS);
    } else if (this.isHidden) {
      this.isHidden = false;
      this.retryMs = FIRST_RETRY_MS;
      this.sync();
    }
  }

  close(): void {
    this.source?.close();
    this.source = null;
    this.openChannels = "";
    for (const timer of [this.syncTimer, this.retryTimer, this.silenceTimer]) clearTimeout(timer);
  }

  /** Waits a moment, because a new page gives back and asks for several channels at once. */
  private syncSoon(): void {
    clearTimeout(this.syncTimer);
    this.syncTimer = setTimeout(() => this.sync(), 20);
  }

  private sync(): void {
    const channels = [...this.users.keys()].sort().join(",");
    if (this.isHidden || channels === this.openChannels) return;
    this.close();
    if (channels) this.open(channels);
  }

  private open(channels: string): void {
    this.openChannels = channels;
    const source = this.connect(`/api/live?channels=${encodeURIComponent(channels)}`);
    this.source = source;
    this.watchSilence();
    // The browser's own "open" event only means that our server answered. "ready" is sent by our
    // server once the exchange has answered too.
    source.addEventListener("ready", () => {
      this.retryMs = FIRST_RETRY_MS;
      this.handlers.onState("connected");
    });
    source.addEventListener("ping", () => this.watchSilence());
    source.addEventListener("message", (event: MessageEvent<string>) => {
      this.watchSilence();
      this.handlers.onMessage(JSON.parse(event.data) as LiveMessage);
    });
    source.addEventListener("error", () => this.retry());
  }

  private watchSilence(): void {
    clearTimeout(this.silenceTimer);
    this.silenceTimer = setTimeout(() => this.retry(), LONGEST_SILENCE_MS);
  }

  private retry(): void {
    this.close();
    this.handlers.onState("offline");
    this.retryTimer = setTimeout(() => this.sync(), this.retryMs);
    this.retryMs = Math.min(this.retryMs * 2, LONGEST_RETRY_MS);
  }
}
