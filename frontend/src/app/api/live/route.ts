import { answerError } from "@/server/answers";
import { refuse } from "@/server/guard";
import { readChannels, streamLive } from "@/server/live";
import { readSettings } from "@/server/settings";

export async function GET(request: Request) {
  const settings = readSettings();
  const refusal = refuse(request, settings);
  if (refusal) return refusal;
  const channels = readChannels(new URL(request.url).searchParams.get("channels"));
  if (!channels) return answerError(422, "invalid_request", "There is no such channel.");
  return streamLive(channels, request.signal, settings);
}
