import { useQuery } from "@tanstack/react-query";
import { fetchPanel, FilterSpec } from "../../lib/api";

type Resp = {
  total_usd: number;
  daily: { ts: string; usd: number }[];
  top_users: { user: string; usd: number }[];
};

const fmtUsd = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  maximumFractionDigits: 4,
});

export function CostPanel({ spec }: { spec: FilterSpec }) {
  const q = useQuery({
    queryKey: ["cost", spec],
    queryFn: () => fetchPanel<Resp>("cost", spec),
  });

  const data = q.data;
  const total = data?.total_usd ?? 0;
  const top = data?.top_users ?? [];

  return (
    <div className="rounded-lg border border-zinc-800 p-4">
      <div className="flex items-baseline justify-between">
        <div className="text-xs uppercase tracking-wider text-zinc-500">
          Cost
        </div>
        <div className="text-2xl font-semibold font-mono">
          {q.isLoading
            ? "…"
            : q.isError
              ? <span className="text-rose-400">err</span>
              : fmtUsd.format(total)}
        </div>
      </div>

      {q.isError && (
        <div className="mt-2 text-xs text-rose-400">
          Failed to load cost — backend or auth issue.
        </div>
      )}

      {top.length === 0 ? (
        <div className="mt-4 text-sm text-zinc-500">
          {q.isLoading
            ? "Loading…"
            : "No per-user breakdown in this scope."}
        </div>
      ) : (
        <div className="mt-4">
          <div className="text-xs uppercase tracking-wider text-zinc-500 mb-2">
            Top spenders
          </div>
          <ul className="space-y-1">
            {top.slice(0, 8).map((u) => {
              const pct = total > 0 ? (u.usd / total) * 100 : 0;
              return (
                <li key={u.user} className="text-sm font-mono">
                  <div className="flex justify-between">
                    <span className="truncate text-zinc-300">
                      {u.user.length > 24 ? `${u.user.slice(0, 24)}…` : u.user}
                    </span>
                    <span className="text-zinc-100">{fmtUsd.format(u.usd)}</span>
                  </div>
                  <div className="h-1 mt-0.5 rounded bg-zinc-800">
                    <div
                      className="h-1 rounded bg-emerald-500/60"
                      style={{ width: `${Math.min(100, pct)}%` }}
                    />
                  </div>
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </div>
  );
}
