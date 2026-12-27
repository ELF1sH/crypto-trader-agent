import { forward } from "@/server/forward";
import { refuse } from "@/server/guard";
import { readSettings } from "@/server/settings";

async function handle(request: Request, context: { params: Promise<{ path: string[] }> }) {
  const settings = readSettings();
  return refuse(request, settings) ?? forward(request, (await context.params).path, settings);
}

export { handle as DELETE, handle as GET, handle as PATCH, handle as POST, handle as PUT };
