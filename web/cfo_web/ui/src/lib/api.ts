export type FilterSpec = {
  user?: string;
  users?: string;
  team?: string;
  app_entrypoint?: string;
  source?: string;
  host?: string;
  range?: string;
};

function qs(spec: FilterSpec): string {
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(spec)) {
    if (v !== undefined && v !== "") params.set(k, String(v));
  }
  const s = params.toString();
  return s ? `?${s}` : "";
}

export async function fetchPanel<T>(path: string, spec: FilterSpec): Promise<T> {
  const res = await fetch(`/api/${path}${qs(spec)}`, {
    credentials: "same-origin",
  });
  if (!res.ok) throw new Error(`/api/${path} → ${res.status}`);
  return (await res.json()) as T;
}

export type Role = "admin" | "member" | "viewer";

export function readRoleFromCookieOrFallback(): Role {
  // The role is exposed via the X-Auth-Role response header upstream; the
  // SPA learns it via the bootstrap /api/me endpoint. Until that lands in
  // a later milestone the SPA assumes "member" so it doesn't show the admin
  // controls — least-privilege default.
  return "member";
}
