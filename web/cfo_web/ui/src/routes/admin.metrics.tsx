import { createRoute } from "@tanstack/react-router";
import { Route as RootRoute } from "./__root";
import { useState } from "react";

type LookupSeries = {
  labels: Record<string, string>;
  value: string;
  ts: number | null;
};

type LookupResp = {
  name: string;
  series_count: number;
  stale: boolean;
  series: LookupSeries[];
};

async function lookup(name: string): Promise<LookupResp> {
  const r = await fetch(
    `/api/admin/metrics/lookup?name=${encodeURIComponent(name)}`,
    { credentials: "same-origin" },
  );
  if (!r.ok) {
    const body = await r.text();
    throw new Error(`${r.status}: ${body}`);
  }
  return r.json();
}

export const Route = createRoute({
  getParentRoute: () => RootRoute,
  path: "/admin/metrics",
  component: MetricsExplorer,
});

function MetricsExplorer() {
  const [name, setName] = useState("");
  const [submitted, setSubmitted] = useState<string | null>(null);
  const [result, setResult] = useState<LookupResp | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim()) return;
    setLoading(true);
    setErr(null);
    setResult(null);
    setSubmitted(name);
    try {
      const out = await lookup(name.trim());
      setResult(out);
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="p-6 space-y-6">
      <div>
        <h1 className="text-lg font-semibold">Metrics explorer</h1>
        <p className="text-sm text-zinc-500 mt-1">
          Look up any Prometheus metric series by name (e.g.{" "}
          <span className="font-mono">claude_code_token_usage_tokens_total</span>{" "}
          or a custom probe like{" "}
          <span className="font-mono">jeff_verification_probe_ratio</span>).
        </p>
      </div>

      <form onSubmit={onSubmit} className="flex items-center gap-2">
        <input
          className="flex-1 max-w-xl bg-zinc-900 rounded px-3 py-2 text-sm font-mono"
          placeholder="metric_name"
          value={name}
          onChange={(e) => setName(e.target.value)}
          autoFocus
          spellCheck={false}
        />
        <button
          type="submit"
          className="px-4 py-2 rounded bg-emerald-700/70 text-sm hover:bg-emerald-600/70 disabled:opacity-50"
          disabled={loading || !name.trim()}
        >
          {loading ? "Looking up…" : "Look up"}
        </button>
      </form>

      {err && (
        <div className="rounded border border-rose-700 bg-rose-950/40 px-4 py-2 text-sm text-rose-300">
          {err}
        </div>
      )}

      {result && (
        <div className="space-y-3">
          <div className="text-sm text-zinc-400">
            <span className="font-mono text-zinc-200">{result.name}</span> —{" "}
            {result.series_count} series
            {result.stale && (
              <span className="ml-2 px-1.5 py-0.5 rounded bg-amber-700/30 text-amber-300 text-xs">
                stale (last seen within 1h)
              </span>
            )}
            {submitted && submitted !== result.name && (
              <span className="ml-2 text-zinc-500">(requested {submitted})</span>
            )}
          </div>

          {result.series.length === 0 && (
            <div className="text-sm text-zinc-500">
              No series. Either the metric isn&rsquo;t being scraped yet, or
              the name is wrong.
            </div>
          )}

          {result.series.map((s, i) => (
            <div
              key={i}
              className="rounded border border-zinc-800 p-3 space-y-2"
            >
              <div className="flex items-baseline justify-between">
                <div className="text-xs uppercase tracking-wider text-zinc-500">
                  series {i + 1}
                </div>
                <div className="text-lg font-semibold font-mono">
                  {s.value}
                </div>
              </div>
              <ul className="text-xs font-mono space-y-0.5">
                {Object.entries(s.labels).map(([k, v]) => (
                  <li key={k} className="flex">
                    <span className="text-zinc-500 w-44 truncate" title={k}>
                      {k}
                    </span>
                    <span className="text-zinc-200 truncate" title={v}>
                      {v}
                    </span>
                  </li>
                ))}
              </ul>
              {s.ts && (
                <div className="text-xs text-zinc-600 font-mono">
                  evaluated_at {new Date(s.ts * 1000).toISOString()}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
