import { useQuery } from "@tanstack/react-query";
import { fetchPanel, FilterSpec } from "../../lib/api";

type Item = {
  model: string;
  requests: number;
  sessions: number;
  users: number;
  cost_usd: number;
  input_tokens: number;
  output_tokens: number;
  cache_read_tokens: number;
  cache_creation_tokens: number;
  avg_duration_ms: number;
  p95_duration_ms: number;
  // List rates from the static pricing table (null if model unknown).
  rate_input_per_mtok: number | null;
  rate_output_per_mtok: number | null;
  rate_cache_read_per_mtok: number | null;
  rate_cache_creation_per_mtok: number | null;
  // Observed blended rate from cost / total_tokens (per Mtok).
  observed_blended_per_mtok: number;
};

type Resp = {
  items: Item[];
  total_cost_usd: number;
  total_tokens: number;
  blended_cost_per_mtok: number;
};

const fmt = new Intl.NumberFormat("en-US");
const fmtUsd = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  maximumFractionDigits: 4,
});
const fmtRate = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  maximumFractionDigits: 2,
});

function fmtMs(ms: number): string {
  if (ms >= 1000) return `${(ms / 1000).toFixed(1)}s`;
  return `${ms}ms`;
}

function Rate({ v }: { v: number | null }) {
  if (v == null) return <span className="text-zinc-600">—</span>;
  return <span>{fmtRate.format(v)}</span>;
}

export function ModelsPanel({ spec }: { spec: FilterSpec }) {
  const q = useQuery({
    queryKey: ["models/usage", spec],
    queryFn: () => fetchPanel<Resp>("models/usage", spec),
  });

  const data = q.data;
  const items = data?.items ?? [];
  const maxCost = items.reduce((m, i) => Math.max(m, i.cost_usd), 0.0001);

  return (
    <div className="rounded-lg border border-zinc-800 col-span-1 md:col-span-2">
      <div className="flex items-baseline justify-between px-4 py-2 border-b border-zinc-800">
        <div className="text-xs uppercase tracking-wider text-zinc-500">
          Models
        </div>
        <div className="text-sm font-mono text-zinc-300">
          {q.isLoading
            ? "…"
            : q.isError
              ? <span className="text-rose-400">err</span>
              : data
                ? (
                  <>
                    {fmtUsd.format(data.total_cost_usd)} ·{" "}
                    {fmt.format(data.total_tokens)} tokens
                    {data.blended_cost_per_mtok > 0 && (
                      <span className="text-zinc-500">
                        {" · "}
                        {fmtRate.format(data.blended_cost_per_mtok)}/Mtok blended
                      </span>
                    )}
                  </>
                )
                : "—"}
        </div>
      </div>

      {q.isError && (
        <div className="px-4 py-3 text-sm text-rose-400">
          Failed to load model usage.
        </div>
      )}

      {!q.isLoading && !q.isError && items.length === 0 && (
        <div className="px-4 py-3 text-sm text-zinc-500">
          No api_request events in this scope.
        </div>
      )}

      {items.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm font-mono min-w-[960px]">
            <thead>
              <tr className="text-left text-xs text-zinc-500">
                <th className="px-4 py-2">Model</th>
                <th className="px-4 py-2 text-right">Requests</th>
                <th className="px-4 py-2 text-right">Input</th>
                <th className="px-4 py-2 text-right">Output</th>
                <th className="px-4 py-2 text-right whitespace-nowrap">
                  Cache read
                </th>
                <th
                  className="px-4 py-2 text-right text-amber-400/70 whitespace-nowrap"
                  title="List price $ per 1M input tokens"
                >
                  $/M in
                </th>
                <th
                  className="px-4 py-2 text-right text-amber-400/70 whitespace-nowrap"
                  title="List price $ per 1M output tokens"
                >
                  $/M out
                </th>
                <th
                  className="px-4 py-2 text-right text-amber-400/70 whitespace-nowrap"
                  title="List price $ per 1M cache-read tokens"
                >
                  $/M cr
                </th>
                <th
                  className="px-4 py-2 text-right text-amber-400/70 whitespace-nowrap"
                  title="List price $ per 1M cache-creation tokens"
                >
                  $/M cc
                </th>
                <th className="px-4 py-2 text-right">Avg</th>
                <th className="px-4 py-2 text-right">p95</th>
                <th className="px-4 py-2 text-right">Cost</th>
              </tr>
            </thead>
            <tbody>
              {items.map((i) => {
                const pct = (i.cost_usd / maxCost) * 100;
                return (
                  <tr
                    key={i.model}
                    className="border-t border-zinc-900"
                  >
                    <td
                      className="px-4 py-2 relative max-w-[220px]"
                      title={i.model}
                    >
                      <div
                        className="absolute inset-y-0 left-0 bg-amber-500/10 rounded-r"
                        style={{ width: `${pct}%` }}
                        aria-hidden="true"
                      />
                      <span className="relative block truncate">{i.model}</span>
                    </td>
                    <td className="px-4 py-2 text-right">
                      {fmt.format(i.requests)}
                    </td>
                    <td className="px-4 py-2 text-right text-zinc-400">
                      {fmt.format(i.input_tokens)}
                    </td>
                    <td className="px-4 py-2 text-right text-zinc-400">
                      {fmt.format(i.output_tokens)}
                    </td>
                    <td className="px-4 py-2 text-right text-zinc-400">
                      {fmt.format(i.cache_read_tokens)}
                    </td>
                    <td className="px-4 py-2 text-right text-amber-300/80">
                      <Rate v={i.rate_input_per_mtok} />
                    </td>
                    <td className="px-4 py-2 text-right text-amber-300/80">
                      <Rate v={i.rate_output_per_mtok} />
                    </td>
                    <td className="px-4 py-2 text-right text-amber-300/80">
                      <Rate v={i.rate_cache_read_per_mtok} />
                    </td>
                    <td className="px-4 py-2 text-right text-amber-300/80">
                      <Rate v={i.rate_cache_creation_per_mtok} />
                    </td>
                    <td className="px-4 py-2 text-right text-zinc-400">
                      {fmtMs(i.avg_duration_ms)}
                    </td>
                    <td className="px-4 py-2 text-right text-zinc-400">
                      {fmtMs(i.p95_duration_ms)}
                    </td>
                    <td className="px-4 py-2 text-right whitespace-nowrap">
                      {fmtUsd.format(i.cost_usd)}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
