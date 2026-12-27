import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/app/api/v1/[...path]/route";
import * as live from "@/app/api/live/route";
import { ADMIN_KEY, FakeApi } from "./fake-api";

const HOST = "localhost:3000";
const ACCOUNT = "7d0c1f9e-5a0b-4f0e-9a51-2f7f0c1b7f11";
let fake: FakeApi;

beforeEach(async () => {
  fake = new FakeApi();
  vi.stubEnv("API_URL", await fake.start());
  vi.stubEnv("ADMIN_API_KEY", ADMIN_KEY);
  vi.stubEnv("DASHBOARD_HOSTS", "trader.home");
});
afterEach(async () => {
  vi.unstubAllEnvs();
  await fake.stop();
});

function call(
  method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE",
  path: string,
  headers: Record<string, string> = {},
  body?: string,
) {
  const request = new Request(`http://${HOST}/api/v1/${path}`, {
    method,
    headers: { host: HOST, ...headers },
    body,
  });
  const segments = new URL(request.url).pathname.replace("/api/v1/", "").split("/");
  return api[method](request, { params: Promise.resolve({ path: segments }) });
}

const OWN = { origin: `http://${HOST}` };

describe("requests to the API", () => {
  it("adds the admin key on the server and never returns it", async () => {
    fake.answer.body = '{"items":[]}';
    const answer = await call("GET", "market/candles?interval=1h&limit=10");
    expect(await answer.text()).toBe('{"items":[]}');
    expect(fake.requests[0].url).toBe("/api/v1/market/candles?interval=1h&limit=10");
    expect(fake.requests[0].headers["x-api-key"]).toBe(ADMIN_KEY);
    expect(JSON.stringify([...answer.headers])).not.toContain(ADMIN_KEY);
    expect(answer.headers.get("cache-control")).toBe("no-store");
  });

  it("passes on changes, their body and the API's status", async () => {
    fake.answer = { status: 202, body: '{"status":"pending"}' };
    const answer = await call("POST", `accounts/${ACCOUNT}/orders`, OWN, '{"quantity":"0.1"}');
    expect(answer.status).toBe(202);
    expect(fake.requests[0].body).toBe('{"quantity":"0.1"}');
    fake.answer = { status: 204, body: "" };
    expect((await call("DELETE", `accounts/${ACCOUNT}/api-keys/1`, OWN)).status).toBe(204);
  });

  it("does not pass on the browser's own headers", async () => {
    await call("GET", "accounts", { cookie: "a=b", "x-api-key": "other" });
    expect(fake.requests[0].headers.cookie).toBeUndefined();
    expect(fake.requests[0].headers["x-api-key"]).toBe(ADMIN_KEY);
  });

  it("explains a missing API and a wrong admin key", async () => {
    fake.answer = { status: 401, body: '{"error":{"code":"invalid_api_key"}}' };
    const refused = await call("GET", "accounts");
    expect([refused.status, (await refused.json()).error.code]).toEqual([502, "wrong_admin_key"]);
    await fake.stop();
    const gone = await call("GET", "accounts");
    expect([gone.status, (await gone.json()).error.code]).toEqual([502, "api_unreachable"]);
    fake = new FakeApi();
    await fake.start();
  });

  it("cannot be led to other addresses of the API", async () => {
    const request = new Request(`http://${HOST}/api/v1/x`, { headers: { host: HOST } });
    for (const path of [["..", "..", "docs"], ["accounts", "a/b"], ["accounts?x"], [""]]) {
      const answer = await api.GET(request, { params: Promise.resolve({ path }) });
      expect(answer.status).toBe(404);
    }
    expect(fake.requests).toEqual([]);
  });
});

describe("requests from other websites", () => {
  const order = `accounts/${ACCOUNT}/orders`;

  it.each([
    ["another website", { origin: "https://evil.example" }],
    ["another port on this computer", { origin: "http://localhost:9999" }],
    ["no origin", {}],
    ["a hidden origin", { origin: "null" }],
    ["a cross-site request", { ...OWN, "sec-fetch-site": "cross-site" }],
    ["a same-site request", { ...OWN, "sec-fetch-site": "same-site" }],
  ])("refuses a change from %s", async (_name, headers) => {
    for (const method of ["POST", "PUT", "PATCH", "DELETE"] as const) {
      const answer = await call(method, order, headers as Record<string, string>);
      expect([answer.status, (await answer.json()).error.code]).toEqual([403, "wrong_origin"]);
    }
    expect(fake.requests).toEqual([]);
  });

  it.each(["evil.example", "evil.example:3000", "localhost.evil.example", ""])(
    "refuses the address %j, even with a matching origin",
    async (host) => {
      const headers = { host, origin: `http://${host || "x"}` };
      expect((await call("GET", "accounts", headers)).status).toBe(403);
      expect((await call("POST", order, headers)).status).toBe(403);
      const request = new Request(`http://${HOST}/api/live?channels=ticker`, { headers });
      expect((await live.GET(request)).status).toBe(403);
      expect(fake.requests).toEqual([]);
    },
  );

  it.each(["localhost:3000", "127.0.0.1:3000", "192.168.1.20:3000", "[::1]:3000", "trader.home"])(
    "accepts its own address %s",
    async (host) => {
      const headers = { host, origin: `http://${host}`, "sec-fetch-site": "same-origin" };
      expect((await call("POST", order, headers, "{}")).status).toBe(200);
    },
  );
});

describe("the live stream", () => {
  async function open(channels = `ticker,account:${ACCOUNT}`) {
    const stop = new AbortController();
    const request = new Request(`http://${HOST}/api/live?channels=${channels}`, {
      headers: { host: HOST },
      signal: stop.signal,
    });
    const answer = await live.GET(request);
    const reader = answer.body!.pipeThrough(new TextDecoderStream()).getReader();
    let text = "";
    const until = async (part: string) => {
      while (!text.includes(part)) {
        const { done, value } = await reader.read();
        if (done) throw new Error(`the stream ended before ${part}`);
        text += value;
      }
      return text;
    };
    return { answer, reader, stop, until };
  }

  it("subscribes with the admin key and passes messages on unchanged", async () => {
    const { answer, until, stop } = await open();
    expect(answer.headers.get("content-type")).toContain("text/event-stream");
    await until("event: ready");
    await vi.waitFor(() => expect(fake.messages).toHaveLength(1));
    expect(JSON.parse(fake.messages[0])).toEqual({
      action: "subscribe",
      channels: ["ticker", `account:${ACCOUNT}`],
    });
    expect(fake.requests[0].headers["x-api-key"]).toBe(ADMIN_KEY);
    const message = '{"channel":"ticker","type":"ticker","data":{"last_price":"1"}}';
    fake.sockets[0].send(message);
    expect(await until("last_price")).toContain(`data: ${message}\n\n`);
    stop.abort();
  });

  it("closes the API connection when the browser leaves", async () => {
    const { until, stop } = await open();
    await until("event: ready");
    const closed = new Promise((done) => fake.sockets[0].on("close", done));
    stop.abort();
    await closed;
  });

  it("ends when the API goes away, so the browser connects again", async () => {
    const { until, reader } = await open();
    await until("event: ready");
    fake.sockets[0].close(1011);
    let done = false;
    while (!done) ({ done } = await reader.read());
  });

  it("drops old prices for a slow browser, but no account messages", async () => {
    const { until, stop } = await open();
    await until("event: ready");
    const filler = "x".repeat(1000);
    for (let n = 0; n < 1500; n++) {
      fake.sockets[0].send(JSON.stringify({ channel: "ticker", type: "ticker", n, filler }));
      if (n % 100 === 0) {
        fake.sockets[0].send(JSON.stringify({ channel: "account:1", type: "order_updated", n }));
      }
    }
    fake.sockets[0].send('{"channel":"account:1","type":"last"}');
    // Nothing is read until all of it has arrived.
    await new Promise((done) => setTimeout(done, 300));
    const text = await until('"last"');
    expect(text.match(/order_updated/g)).toHaveLength(15);
    expect(text.match(/"type":"ticker"/g)!.length).toBeLessThan(600);
    stop.abort();
  });

  it.each(["", "secrets", "account:1", "candles:2h", "ticker,admin"])(
    "refuses the channels %j",
    async (channels) => {
      const request = new Request(`http://${HOST}/api/live?channels=${channels}`, {
        headers: { host: HOST },
      });
      expect((await live.GET(request)).status).toBe(422);
      expect(fake.requests).toEqual([]);
    },
  );
});
