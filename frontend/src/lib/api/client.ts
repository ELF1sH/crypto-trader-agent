import createClient from "openapi-fetch";
import type { paths } from "./schema";

/** The dashboard's own server passes these requests on to the exchange. */
export const api = createClient<paths>({
  baseUrl: typeof window === "undefined" ? "http://localhost" : window.location.origin,
  fetch: (request) => globalThis.fetch(request),
});

interface Problem {
  field: string;
  message: string;
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly problems: readonly Problem[] = [],
  ) {
    super(message);
    this.name = "ApiError";
  }
}

/** The data of an answer, or an ApiError with a message that can be shown. */
export async function read<T>(
  request: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  let answer;
  try {
    answer = await request;
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(0, "no_connection", "The dashboard's server does not answer.");
  }
  if (answer.response.ok) return answer.data as T;
  throw toApiError(answer.response.status, answer.error);
}

function toApiError(status: number, body: unknown): ApiError {
  const error = (body as { error?: Record<string, unknown> } | undefined)?.error;
  if (typeof error?.code !== "string" || typeof error.message !== "string") {
    return new ApiError(status, "unknown", `The request failed with status ${status}.`);
  }
  const { problems, field } = (error.details ?? {}) as { problems?: Problem[]; field?: string };
  const found = problems ?? (field ? [{ field, message: error.message }] : []);
  const message = problems?.length ? problems.map(describe).join(" ") : error.message;
  return new ApiError(status, error.code, message, found);
}

const describe = ({ field, message }: Problem) => `${field.replaceAll("_", " ")}: ${message}.`;

export function errorText(error: unknown): string {
  return error instanceof Error ? error.message : "Something went wrong.";
}
