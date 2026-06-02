import { createRoute } from "@tanstack/react-router";
import { Route as RootRoute } from "./__root";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

type IssueResp = { code: string; expires_at: string; ttl_seconds: number };
type TokenRow = {
  id: number;
  user_id: number;
  machine_id: string;
  machine_name: string | null;
  issued_at: string | null;
  last_seen_at: string | null;
  revoked_at: string | null;
};
type ListResp = { tokens: TokenRow[] };

async function issueCode(): Promise<IssueResp> {
  const r = await fetch("/api/agent/connect-code", {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: "{}",
  });
  if (!r.ok) throw new Error(`/api/agent/connect-code → ${r.status}`);
  return r.json();
}

async function listMine(): Promise<TokenRow[]> {
  const r = await fetch("/api/agent/tokens?mine=1", { credentials: "same-origin" });
  if (!r.ok) throw new Error(`/api/agent/tokens → ${r.status}`);
  const doc: ListResp = await r.json();
  return doc.tokens;
}

async function revoke(id: number): Promise<void> {
  const r = await fetch(`/api/agent/tokens/${id}`, {
    method: "DELETE",
    credentials: "same-origin",
  });
  if (!r.ok) throw new Error(`/api/agent/tokens/${id} → ${r.status}`);
}

function ConnectPage() {
  const qc = useQueryClient();
  const [otc, setOtc] = useState<IssueResp | null>(null);
  const mine = useQuery({ queryKey: ["agent-tokens-mine"], queryFn: listMine });
  const issueM = useMutation({
    mutationFn: issueCode,
    onSuccess: (r) => setOtc(r),
  });
  const revokeM = useMutation({
    mutationFn: revoke,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["agent-tokens-mine"] }),
  });

  return (
    <div className="max-w-3xl space-y-6">
      <h1 className="text-xl font-semibold">Connect this machine</h1>
      <p className="text-sm text-zinc-400">
        Issue a single-use code, then on the target host run{" "}
        <code className="bg-zinc-900 px-2 py-0.5 rounded">cc-agent connect --code &lt;code&gt;</code>.
      </p>
      <button
        className="bg-zinc-900 px-3 py-1.5 rounded text-sm border border-zinc-800 hover:border-zinc-600"
        onClick={() => issueM.mutate()}
        disabled={issueM.isPending}
      >
        {issueM.isPending ? "Issuing…" : "Issue code"}
      </button>
      {otc && (
        <div className="rounded border border-zinc-800 p-4 space-y-2">
          <div className="text-xs uppercase tracking-wide text-zinc-500">One-time code</div>
          <div className="font-mono text-2xl tracking-widest">{otc.code}</div>
          <div className="text-xs text-zinc-500">
            Expires in {otc.ttl_seconds}s ({otc.expires_at}). Single use.
          </div>
        </div>
      )}

      <div className="space-y-3">
        <h2 className="text-sm uppercase tracking-wide text-zinc-500">Connected machines</h2>
        {mine.isLoading && <div className="text-zinc-500 text-sm">loading…</div>}
        {mine.data?.length === 0 && (
          <div className="text-zinc-500 text-sm">No machines connected yet.</div>
        )}
        {mine.data?.map((t) => (
          <div
            key={t.id}
            className="rounded border border-zinc-800 p-3 flex items-center justify-between"
          >
            <div>
              <div className="font-mono text-sm">{t.machine_name || t.machine_id}</div>
              <div className="text-xs text-zinc-500">
                issued {t.issued_at} · last seen {t.last_seen_at || "—"}{" "}
                {t.revoked_at ? "· revoked" : ""}
              </div>
            </div>
            {!t.revoked_at && (
              <button
                className="text-xs text-rose-400 hover:text-rose-300"
                onClick={() => revokeM.mutate(t.id)}
              >
                Revoke
              </button>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

export const Route = createRoute({
  getParentRoute: () => RootRoute,
  path: "/me/connect",
  component: ConnectPage,
});
