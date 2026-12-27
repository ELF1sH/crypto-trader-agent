import "server-only";
import { isIP } from "node:net";
import { answerError } from "./answers";
import type { Settings } from "./settings";

const SAFE_METHODS = new Set(["GET", "HEAD"]);

/**
 * The dashboard has no login, so these checks are what keeps other websites out. Every route
 * handler must call this first. Returns the refusal, or null if the request may go on.
 *
 * - The address must be one of ours. Otherwise a website could point its own domain at this
 *   computer, and the browser would treat the dashboard as part of that website.
 * - A request that changes something must come from the dashboard's own pages.
 */
export function refuse(request: Request, settings: Pick<Settings, "hosts">): Response | null {
  const host = request.headers.get("host")?.toLowerCase() ?? "";
  if (!isOwnHost(host, settings.hosts)) {
    return answerError(
      403,
      "unknown_host",
      "This address is not allowed. Add it to DASHBOARD_HOSTS.",
    );
  }
  const site = request.headers.get("sec-fetch-site");
  const isOtherSite = site !== null && site !== "same-origin" && site !== "none";
  const isChange = !SAFE_METHODS.has(request.method);
  if (isOtherSite || (isChange && originHost(request) !== host)) {
    return answerError(403, "wrong_origin", "Requests from other websites are refused.");
  }
  return null;
}

function originHost(request: Request): string | null {
  try {
    return new URL(request.headers.get("origin") ?? "").host;
  } catch {
    return null;
  }
}

function isOwnHost(host: string, allowed: ReadonlySet<string>): boolean {
  let name: string;
  try {
    name = new URL(`http://${host}`).hostname;
  } catch {
    return false;
  }
  // A plain IP address cannot be pointed somewhere else, so it is always safe.
  const isAddress = isIP(name.replace(/^\[|\]$/g, "")) !== 0;
  return isAddress || name === "localhost" || allowed.has(name);
}
