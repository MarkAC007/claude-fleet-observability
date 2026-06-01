import { useQuery } from "@tanstack/react-query";
import { fetchPanel, FilterSpec } from "../../lib/api";

type Resp = { fires: number; pairs: number; p95_ms_paired: number };

export function HookActivity({ spec }: { spec: FilterSpec }) {
  const q = useQuery({
    queryKey: ["hooks_activity", spec],
    queryFn: () => fetchPanel<Resp>("hooks/activity", spec),
  });
  return (
    <div className="rounded-lg border border-zinc-800 p-4 grid grid-cols-3 gap-3">
      <div>
        <div className="text-xs uppercase text-zinc-500">Fires</div>
        <div className="text-xl font-mono">{q.data?.fires ?? "—"}</div>
      </div>
      <div>
        <div className="text-xs uppercase text-zinc-500">Pairs</div>
        <div className="text-xl font-mono">{q.data?.pairs ?? "—"}</div>
      </div>
      <div>
        <div className="text-xs uppercase text-zinc-500">p95 ms</div>
        <div className="text-xl font-mono">{q.data?.p95_ms_paired ?? "—"}</div>
      </div>
    </div>
  );
}
