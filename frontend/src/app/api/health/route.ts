import { readSettings } from "@/server/settings";

export const dynamic = "force-dynamic";

/** For Docker: the server runs and has its settings. The API has its own check. */
export function GET() {
  readSettings();
  return Response.json({ status: "ok" });
}
