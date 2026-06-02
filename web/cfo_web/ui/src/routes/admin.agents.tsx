import { createRoute } from "@tanstack/react-router";
import { Route as RootRoute } from "./__root";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

type TokenRow = {
  id: number;
  user_id: number;
  machine_id: string;
  machine_name: string | null;
  issued_at: string | null;
  last_seen_at: string | null;
  revoked_at: string | null;
};

async function listAll(): Promise<TokenRow[]> {
  const r = await fetch("/api/agent/tokens", { credentials: "same-origin" });
  if (!r.ok) throw new Error(`/api/agent/tokens → ${r.status}`);
  const doc = await r.json();
  return doc.tokens as TokenRow[];
}

async function revoke(id: number): Promise<void> {
  const r = await fetch(`/api/agent/tokens/${id}`, {
    method: "DELETE",
    credentials: "same-origin",
  });
  if (!r.ok) throw new Error(`/api/agent/tokens/${id} → ${r.status}`);
}

function AdminAgentsPage() {
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["agent-tokens-all"], queryFn: listAll });
  const revokeM = useMutation({
    mutationFn: revoke,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["agent-tokens-all"] }),
  });

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold">cc-agent inventory</h1>
      {list.isLoading && <div className="text-zinc-500">loading…</div>}
      <table className="w-full text-sm">
        <thead className="text-xs uppercase tracking-wide text-zinc-500">
          <tr>
            <th className="text-left py-2">User</th>
            <th className="text-left py-2">Machine</th>
            <th className="text-left py-2">Issued</th>
            <th className="text-left py-2">Last seen</th>
            <th className="text-left py-2">Status</th>
            <th className="text-right py-2"></th>
          </tr>
        </thead>
        <tbody>
          {list.data?.map((t) => (
            <tr key={t.id} className="border-t border-zinc-900">
              <td className="py-2">{t.user_id}</td>
              <td className="py-2 font-mono">{t.machine_name || t.machine_id}</td>
              <td className="py-2 text-zinc-500">{t.issued_at}</td>
              <td className="py-2 text-zinc-500">{t.last_seen_at || "—"}</td>
              <td className="py-2">
                {t.revoked_at ? (
                  <span className="text-rose-400">revoked</span>
                ) : (
                  <span className="text-emerald-400">active</span>
                )}
              </td>
              <td className="py-2 text-right">
                {!t.revoked_at && (
                  <button
                    className="text-xs text-rose-400 hover:text-rose-300"
                    onClick={() => revokeM.mutate(t.id)}
                  >
                    Revoke
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export const Route = createRoute({
  getParentRoute: () => RootRoute,
  path: "/admin/agents",
  component: AdminAgentsPage,
});
