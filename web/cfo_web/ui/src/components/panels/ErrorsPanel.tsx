import { useQuery } from "@tanstack/react-query";
import { fetchPanel, FilterSpec } from "../../lib/api";

type Item = {
  ts: string;
  session_id: string;
  user: string;
  model: string;
  error_type: string;
  message: string;
  status_code: string;
};

type Resp = {
  total: number;
  items: Item[];
  by_type: { error_type: string; count: number }[];
  by_model: { model: string; count: number }[];
};

export function ErrorsPanel({ spec }: { spec: FilterSpec }) {
  const q = useQuery({
    queryKey: ["errors", spec],
    queryFn: () => fetchPanel<Resp>("errors", spec),
  });

  const data = q.data;
  const items = data?.items ?? [];
  const byType = data?.by_type ?? [];
  const byModel = data?.by_model ?? [];
  const total = data?.total ?? 0;

  return (
    <div className="rounded-lg border border-zinc-800 p-4 space-y-4">
      <div className="flex items-baseline justify-between">
        <div className="text-xs uppercase tracking-wider text-zinc-500">
          Errors
        </div>
        <div className="text-2xl font-semibold font-mono">
          {q.isLoading
            ? "…"
            : q.isError
              ? <span className="text-rose-400">err</span>
              : total}
        </div>
      </div>

      {q.isError && (
        <div className="text-xs text-rose-400">
          Failed to load — backend or auth issue.
        </div>
      )}

      {total > 0 && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          <div>
            <div className="text-xs uppercase text-zinc-500 mb-1">By type</div>
            <ul className="space-y-0.5">
              {byType.slice(0, 5).map((b) => (
                <li
                  key={b.error_type}
                  className="text-xs font-mono flex justify-between"
                >
                  <span className="truncate text-zinc-300 pr-2" title={b.error_type}>
                    {b.error_type}
                  </span>
                  <span className="text-zinc-100">{b.count}</span>
                </li>
              ))}
            </ul>
          </div>
          <div>
            <div className="text-xs uppercase text-zinc-500 mb-1">By model</div>
            <ul className="space-y-0.5">
              {byModel.slice(0, 5).map((b) => (
                <li
                  key={b.model}
                  className="text-xs font-mono flex justify-between"
                >
                  <span className="truncate text-zinc-300 pr-2">{b.model}</span>
                  <span className="text-zinc-100">{b.count}</span>
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}

      <div>
        <div className="text-xs uppercase text-zinc-500 mb-1">Recent</div>
        {items.length === 0 ? (
          <div className="text-sm text-zinc-500">
            {q.isLoading ? "Loading…" : "No errors in this scope."}
          </div>
        ) : (
          <ul className="space-y-1.5">
            {items.slice(0, 6).map((it, i) => (
              <li
                key={`${it.ts}-${i}`}
                className="text-xs font-mono border-l-2 border-rose-500/50 pl-2"
              >
                <div className="text-zinc-400">{it.ts.slice(0, 19)}</div>
                <div className="text-zinc-100">
                  {it.error_type || "(unspecified)"}
                  {it.status_code && (
                    <span className="ml-1 text-zinc-500">[{it.status_code}]</span>
                  )}
                </div>
                <div className="text-zinc-500">
                  {it.model} · session {it.session_id.slice(0, 8)}
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
