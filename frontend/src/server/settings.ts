import "server-only";

export interface Settings {
  apiUrl: string;
  adminKey: string;
  hosts: ReadonlySet<string>;
}

/** Read on every use, so the image holds no settings and a missing one gives a clear error. */
export function readSettings(env: Record<string, string | undefined> = process.env): Settings {
  const adminKey = env.ADMIN_API_KEY;
  if (!adminKey) throw new Error("ADMIN_API_KEY is not set");
  return {
    apiUrl: (env.API_URL ?? "http://127.0.0.1:8000").replace(/\/+$/, ""),
    adminKey,
    hosts: new Set(
      (env.DASHBOARD_HOSTS ?? "")
        .split(",")
        .map((host) => host.trim().toLowerCase())
        .filter(Boolean),
    ),
  };
}
