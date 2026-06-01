import { createRoute } from "@tanstack/react-router";
import { Route as RootRoute } from "./__root";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

type ReleaseCfg = {
  channel: string;
  current_version: string | null;
  min_compatible_version: string | null;
  release_url_template: string | null;
  updated_at: string;
  platforms: Record<string, { url: string | null; signature_url: string | null }>;
};

async function fetchRelease(): Promise<ReleaseCfg> {
  // The release pointer is bearer-only on the M6 daemon path; the admin UI
  // proxies via the same endpoint with the org-shared bearer in the
  // CFO_AGENT_TOKEN env (server-side adds Authorization).
  const r = await fetch("/api/agent/release", {
    credentials: "same-origin",
    headers: { "Authorization": "Bearer " + (window as any).__cfo_agent_token__ || "" },
  });
  if (!r.ok) throw new Error(`/api/agent/release → ${r.status}`);
  return r.json();
}

async function updateRelease(body: Partial<ReleaseCfg>): Promise<ReleaseCfg> {
  const r = await fetch("/api/agent/release", {
    method: "PUT",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!r.ok) throw new Error(`/api/agent/release → ${r.status}`);
  return r.json();
}

function AdminAgentReleasePage() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["agent-release"], queryFn: fetchRelease });
  const [version, setVersion] = useState("");
  const [minVersion, setMinVersion] = useState("");
  const [urlTpl, setUrlTpl] = useState("");

  useEffect(() => {
    if (q.data) {
      setVersion(q.data.current_version || "");
      setMinVersion(q.data.min_compatible_version || "");
      setUrlTpl(q.data.release_url_template || "");
    }
  }, [q.data]);

  const save = useMutation({
    mutationFn: () =>
      updateRelease({
        current_version: version || null,
        min_compatible_version: minVersion || null,
        release_url_template: urlTpl || null,
      } as Partial<ReleaseCfg>),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["agent-release"] }),
  });

  return (
    <div className="max-w-3xl space-y-5">
      <h1 className="text-xl font-semibold">cc-agent release pointer</h1>
      <div className="space-y-3">
        <label className="block text-xs uppercase tracking-wide text-zinc-500">
          Current version
        </label>
        <input
          className="bg-zinc-900 rounded px-3 py-1.5 text-sm w-full font-mono"
          value={version}
          onChange={(e) => setVersion(e.target.value)}
          placeholder="0.1.0"
        />

        <label className="block text-xs uppercase tracking-wide text-zinc-500">
          Minimum compatible version
        </label>
        <input
          className="bg-zinc-900 rounded px-3 py-1.5 text-sm w-full font-mono"
          value={minVersion}
          onChange={(e) => setMinVersion(e.target.value)}
          placeholder="0.1.0"
        />

        <label className="block text-xs uppercase tracking-wide text-zinc-500">
          Release URL template (optional — defaults to GitHub releases)
        </label>
        <input
          className="bg-zinc-900 rounded px-3 py-1.5 text-sm w-full font-mono"
          value={urlTpl}
          onChange={(e) => setUrlTpl(e.target.value)}
          placeholder="https://mirror.acme.com/cc-agent/{version}/{platform}.pyz"
        />

        <button
          className="bg-zinc-900 px-3 py-1.5 rounded text-sm border border-zinc-800 hover:border-zinc-600"
          onClick={() => save.mutate()}
          disabled={save.isPending}
        >
          {save.isPending ? "Saving…" : "Save"}
        </button>
      </div>
      {q.data?.platforms && (
        <div className="rounded border border-zinc-800 p-3 space-y-2">
          <div className="text-xs uppercase tracking-wide text-zinc-500">
            Resolved per-platform URLs
          </div>
          {Object.entries(q.data.platforms).map(([k, v]) => (
            <div key={k} className="font-mono text-xs">
              <span className="text-zinc-500">{k}:</span> {v.url || "—"}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export const Route = createRoute({
  getParentRoute: () => RootRoute,
  path: "/admin/agents/release",
  component: AdminAgentReleasePage,
});
