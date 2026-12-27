import "server-only";
import { answerError } from "./answers";
import type { Settings } from "./settings";

const TIMEOUT_MS = 15_000;
const LONGEST_BODY = 64 * 1024;
const SEGMENT = /^[A-Za-z0-9_-]+$/;

/** Passes a request on to the API with the admin key, which the browser never sees. */
export async function forward(
  request: Request,
  path: readonly string[],
  settings: Pick<Settings, "apiUrl" | "adminKey">,
): Promise<Response> {
  if (!path.every((segment) => SEGMENT.test(segment))) {
    return answerError(404, "not_found", "There is no such address.");
  }
  const headers = new Headers({ "X-API-Key": settings.adminKey, Accept: "application/json" });
  let body: string | undefined;
  if (request.method !== "GET") {
    body = (await request.text()) || undefined;
    if (body !== undefined) {
      if (body.length > LONGEST_BODY) {
        return answerError(413, "invalid_request", "The request is too large.");
      }
      headers.set("Content-Type", "application/json");
    }
  }
  const url = `${settings.apiUrl}/api/v1/${path.join("/")}${new URL(request.url).search}`;
  let answer: Response;
  let text: string;
  try {
    answer = await fetch(url, {
      method: request.method,
      headers,
      body,
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(TIMEOUT_MS)]),
    });
    text = await answer.text();
  } catch {
    return answerError(502, "api_unreachable", "The exchange does not answer.");
  }
  if (answer.status === 401) {
    return answerError(
      502,
      "wrong_admin_key",
      "The exchange refused the dashboard's admin key. Check ADMIN_API_KEY.",
    );
  }
  return new Response(answer.status === 204 ? null : text, {
    status: answer.status,
    headers: {
      "Content-Type": answer.headers.get("Content-Type") ?? "application/json",
      "Cache-Control": "no-store",
    },
  });
}
