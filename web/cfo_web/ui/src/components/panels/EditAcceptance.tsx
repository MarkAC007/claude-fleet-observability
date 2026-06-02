import { useQuery } from "@tanstack/react-query";
import { fetchPanel, FilterSpec } from "../../lib/api";

type Row = { tool_name: string; accept: number; reject: number; accept_rate: number };
type Resp = { tools: Row[] };

export function EditAcceptance({ spec }: { spec: FilterSpec }) {
  const q = useQuery({
    queryKey: ["edit_acceptance", spec],
    queryFn: () => fetchPanel<Resp>("tools/edit-acceptance", spec),
  });
  return (
    <div className="rounded-lg border border-zinc-800 p-4 space-y-2">
      <div className="text-xs uppercase tracking-wider text-zinc-500">
        Edit acceptance
      </div>
      {q.data?.tools.map((r) => (
        <div key={r.tool_name} className="flex items-center gap-2 font-mono text-sm">
          <div className="w-24">{r.tool_name}</div>
          <div className="flex-1 h-2 rounded bg-zinc-800 overflow-hidden">
            <div
              className="h-full bg-emerald-500"
              style={{ width: `${Math.round(r.accept_rate * 100)}%` }}
            />
          </div>
          <div className="w-16 text-right">
            {Math.round(r.accept_rate * 100)}%
          </div>
        </div>
      ))}
    </div>
  );
}
