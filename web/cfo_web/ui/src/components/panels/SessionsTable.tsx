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

export function SessionsTable({ spec }: { spec: FilterSpec }) {
  const q = useQuery({
    queryKey: ["sessions", spec],
    queryFn: () => fetchPanel<Resp>("sessions", spec),
  });
  return (
    <div className="rounded-lg border border-zinc-800">
      <div className="px-4 py-2 text-sm text-zinc-400 border-b border-zinc-800">
        Sessions {q.data ? `(${q.data.total})` : ""}
      </div>
      <table className="w-full text-sm font-mono">
        <thead>
          <tr className="text-left text-xs text-zinc-500">
            <th className="px-4 py-2">Session</th>
            <th className="px-4 py-2">User</th>
            <th className="px-4 py-2">Started</th>
            <th className="px-4 py-2">Events</th>
          </tr>
        </thead>
        <tbody>
          {q.data?.items?.map((r) => (
            <tr key={r.session_id} className="border-t border-zinc-900">
              <td className="px-4 py-2">{r.session_id.slice(0, 12)}</td>
              <td className="px-4 py-2">
                {r.account_uuid || r.enduser_id || "—"}
              </td>
              <td className="px-4 py-2">{r.started || ""}</td>
              <td className="px-4 py-2 text-right">{r.events ?? 0}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
