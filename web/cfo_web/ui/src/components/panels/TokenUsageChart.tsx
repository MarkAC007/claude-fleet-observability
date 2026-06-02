import { useQuery } from "@tanstack/react-query";
import { fetchPanel, FilterSpec } from "../../lib/api";

type Resp = {
  daily: { date: string; tokens: number }[];
  totals: { total_tokens: number };
};

export function TokenUsageChart({ spec }: { spec: FilterSpec }) {
  const q = useQuery({
    queryKey: ["usage_tokens", spec],
    queryFn: () => fetchPanel<Resp>("usage/tokens", spec),
  });
  const max = q.data ? Math.max(1, ...q.data.daily.map((d) => d.tokens)) : 1;
  return (
    <div className="rounded-lg border border-zinc-800 p-4">
      <div className="flex items-center justify-between">
        <div className="text-xs uppercase tracking-wider text-zinc-500">
          Token usage
        </div>
        <div className="text-sm font-mono">
          {q.data ? q.data.totals.total_tokens.toLocaleString() : ""}
        </div>
      </div>
      <div className="mt-3 flex items-end gap-1 h-24">
        {q.data?.daily.map((d) => (
          <div
            key={d.date}
            className="flex-1 bg-emerald-500/70 rounded-sm"
            style={{ height: `${(d.tokens / max) * 100}%` }}
            title={`${d.date}: ${d.tokens}`}
          />
        ))}
      </div>
    </div>
  );
}
