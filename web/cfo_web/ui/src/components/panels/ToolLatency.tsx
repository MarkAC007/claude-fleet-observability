import { useQuery } from "@tanstack/react-query";
import { fetchPanel, FilterSpec } from "../../lib/api";

type Row = { tool_name: string; calls: number; p50_ms: number; p95_ms: number; max_ms: number };
type Resp = { tools: Row[] };

export function ToolLatency({ spec }: { spec: FilterSpec }) {
  const q = useQuery({
    queryKey: ["tools_latency", spec],
    queryFn: () => fetchPanel<Resp>("tools/latency", spec),
  });
  return (
    <div className="rounded-lg border border-zinc-800">
      <div className="px-4 py-2 text-xs uppercase tracking-wider text-zinc-500 border-b border-zinc-800">
        Tool latency (ms)
      </div>
      <table className="w-full text-sm font-mono">
        <thead>
          <tr className="text-left text-xs text-zinc-500">
            <th className="px-4 py-2">Tool</th>
            <th className="px-4 py-2 text-right">calls</th>
            <th className="px-4 py-2 text-right">p50</th>
            <th className="px-4 py-2 text-right">p95</th>
            <th className="px-4 py-2 text-right">max</th>
          </tr>
        </thead>
        <tbody>
          {q.data?.tools.map((r) => (
            <tr key={r.tool_name} className="border-t border-zinc-900">
              <td className="px-4 py-2">{r.tool_name}</td>
              <td className="px-4 py-2 text-right">{r.calls}</td>
              <td className="px-4 py-2 text-right">{r.p50_ms}</td>
              <td className="px-4 py-2 text-right">{r.p95_ms}</td>
              <td className="px-4 py-2 text-right">{r.max_ms}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
