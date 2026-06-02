import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { fetchPanel, FilterSpec } from "../../lib/api";

type Row = {
  session_id: string;
  account_uuid?: string;
  enduser_id?: string;
  started?: string;
  ended?: string;
  events?: number;
};
type Resp = { items: Row[]; total: number; limit: number; offset: number };

const fmt = new Intl.NumberFormat("en-US");

export function SessionsTable({ spec }: { spec: FilterSpec }) {
  // Collapsed by default — the sessions list is high-volume and not
  // useful at-a-glance compared to the KPIs / cost / errors panels above.
  // Expand on demand.
  const [expanded, setExpanded] = useState(false);

  const q = useQuery({
    queryKey: ["sessions", spec],
    queryFn: () => fetchPanel<Resp>("sessions", spec),
    // Don't fetch until the user expands — keeps the dashboard render
    // cheap when the panel is collapsed (default).
    enabled: expanded,
  });

  const total = q.data?.total;

  return (
    <div className="rounded-lg border border-zinc-800">
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        className="w-full px-4 py-2 flex items-center justify-between text-sm text-zinc-300 hover:bg-zinc-900/40 transition-colors"
        aria-expanded={expanded}
      >
        <span className="flex items-center gap-2">
          <span className="text-zinc-500 text-xs">
            {expanded ? "▾" : "▸"}
          </span>
          <span>Sessions</span>
          {total !== undefined && (
            <span className="text-zinc-500">({fmt.format(total)})</span>
          )}
        </span>
        <span className="text-xs text-zinc-500">
          {expanded ? "click to collapse" : "click to expand"}
        </span>
      </button>

      {expanded && (
        <div className="border-t border-zinc-800">
          {q.isLoading && (
            <div className="px-4 py-3 text-sm text-zinc-500">Loading…</div>
          )}
          {q.isError && (
            <div className="px-4 py-3 text-sm text-rose-400">
              Failed to load sessions — backend or auth issue.
            </div>
          )}
          {q.data && (
            <table className="w-full text-sm font-mono">
              <thead>
                <tr className="text-left text-xs text-zinc-500">
                  <th className="px-4 py-2">Session</th>
                  <th className="px-4 py-2">User</th>
                  <th className="px-4 py-2">Started</th>
                  <th className="px-4 py-2 text-right">Events</th>
                </tr>
              </thead>
              <tbody>
                {q.data.items?.map((r) => (
                  <tr key={r.session_id} className="border-t border-zinc-900">
                    <td className="px-4 py-2">{r.session_id.slice(0, 12)}</td>
                    <td className="px-4 py-2">
                      {r.account_uuid || r.enduser_id || "—"}
                    </td>
                    <td className="px-4 py-2">{r.started || ""}</td>
                    <td className="px-4 py-2 text-right">
                      {fmt.format(r.events ?? 0)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}
    </div>
  );
}
