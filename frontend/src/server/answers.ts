import "server-only";

/** The same shape as the API's own errors. */
export function answerError(status: number, code: string, message: string): Response {
  return Response.json(
    { error: { code, message, details: {} } },
    { status, headers: { "Cache-Control": "no-store" } },
  );
}
