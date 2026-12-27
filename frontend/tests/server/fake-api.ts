import { createServer, type IncomingHttpHeaders, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { WebSocketServer, type WebSocket } from "ws";

export const ADMIN_KEY = "admin-key-that-must-stay-on-the-server";

export interface Received {
  method: string;
  url: string;
  headers: IncomingHttpHeaders;
  body: string;
}

/** Stands in for the exchange's API, and remembers what it was asked. */
export class FakeApi {
  readonly requests: Received[] = [];
  readonly sockets: WebSocket[] = [];
  readonly messages: string[] = [];
  answer: { status: number; body: string } = { status: 200, body: "{}" };
  private readonly server: Server;

  constructor() {
    this.server = createServer((request, response) => {
      let body = "";
      request.on("data", (part: Buffer) => (body += part.toString()));
      request.on("end", () => {
        const { method = "", url = "", headers } = request;
        this.requests.push({ method, url, headers, body });
        response.writeHead(this.answer.status, { "Content-Type": "application/json" });
        response.end(this.answer.status === 204 ? undefined : this.answer.body);
      });
    });
    new WebSocketServer({ server: this.server }).on("connection", (socket, request) => {
      this.requests.push({
        method: "WS",
        url: request.url ?? "",
        headers: request.headers,
        body: "",
      });
      this.sockets.push(socket);
      socket.on("message", (data) => this.messages.push(data.toString()));
    });
  }

  async start(): Promise<string> {
    await new Promise<void>((done) => this.server.listen(0, "127.0.0.1", done));
    return `http://127.0.0.1:${(this.server.address() as AddressInfo).port}`;
  }

  async stop(): Promise<void> {
    this.sockets.forEach((socket) => socket.terminate());
    this.server.closeAllConnections();
    await new Promise((done) => this.server.close(done));
  }
}
