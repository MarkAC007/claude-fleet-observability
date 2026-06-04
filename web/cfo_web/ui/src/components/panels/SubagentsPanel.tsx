import { useQuery } from "@tanstack/react-query";
import { fetchPanel, FilterSpec } from "../../lib/api";

type Item = {
  agent_type: string;
  source: string;
  model: string;
  runs: number;
  sessions: number;
  users: number;
  total_tokens: number;
  total_tool_uses: number;
  avg_duration_ms: number;
  p95_duration_ms: number;
};

type Resp = {
  items: Item[];
  total_runs: number;
  total_tokens: number;
};

const fmt = new Intl.NumberFormat("en-US");

function fmtMs(ms: number): string {
  if (ms >= 60_000) return `${(ms / 60_000).toFixed(1)}m`;
  if (ms >= 1000) return `${(ms / 1000).toFixed(1)}s`;
  return `${ms}ms`;
}

export function SubagentsPanel({ spec }: { spec: FilterSpec }) {
  const q = useQuery({
    queryKey: ["subagents/activity", spec],
    queryFn: () => fetchPanel<Resp>("subagents/activity", spec),
  });

  const data = q.data;
  const items = data?.items ?? [];

  return (
    <div className="rounded-lg border border-zinc-800">
      <div className="flex items-baseline justify-between px-4 py-2 border-b border-zinc-800">
        <div className="text-xs uppercase tracking-wider text-zinc-500">
          Subagents
        </div>
        <div className="text-sm font-mono text-zinc-300">
          {q.isLoading
            ? "…"
            : q.isError
              ? <span className="text-rose-400">err</span>
              : data
                ? `${fmt.format(data.total_runs)} runs · ${fmt.format(data.total_tokens)} tokens`
                : "—"}
        </div>
      </div>

      {q.isError && (
        <div className="px-4 py-3 text-sm text-rose-400">
          Failed to load subagents.
        </div>
      )}

      {!q.isLoading && !q.isError && items.length === 0 && (
        <div className="px-4 py-3 text-sm text-zinc-500">
          No subagent runs in this scope.
        </div>
      )}

      {items.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm font-mono min-w-[640px]">
            <thead>
              <tr className="text-left text-xs text-zinc-500">
                <th className="px-4 py-2">Agent type</th>
                <th className="px-4 py-2">Model</th>
                <th className="px-4 py-2 text-right">Runs</th>
                <th className="px-4 py-2 text-right">Tokens</th>
                <th className="px-4 py-2 text-right">Avg</th>
                <th className="px-4 py-2 text-right">p95</th>
              </tr>
            </thead>
            <tbody>
              {items.map((i) => (
                <tr
                  key={`${i.agent_type}-${i.model}`}
                  className="border-t border-zinc-900"
                >
                  <td className="px-4 py-2 max-w-[180px] truncate" title={i.agent_type}>
                    {i.agent_type}
                    {i.source && (
                      <span className="ml-1 text-[10px] text-zinc-500 uppercase">
                        {i.source}
                      </span>
                    )}
                  </td>
                  <td
                    className="px-4 py-2 text-zinc-400 max-w-[160px] truncate"
                    title={i.model}
                  >
                    {i.model || "—"}
                  </td>
                  <td className="px-4 py-2 text-right">{fmt.format(i.runs)}</td>
                  <td className="px-4 py-2 text-right">
                    {fmt.format(i.total_tokens)}
                  </td>
                  <td className="px-4 py-2 text-right">
                    {fmtMs(i.avg_duration_ms)}
                  </td>
                  <td className="px-4 py-2 text-right">
                    {fmtMs(i.p95_duration_ms)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
