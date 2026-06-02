import { createRoute } from "@tanstack/react-router";
import { Route as RootRoute } from "./__root";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

type Entry = {
  id: number;
  server_name: string;
  allowed: boolean;
  notes: string;
};

type ListResp = { entries: Entry[] };

async function listEntries(): Promise<Entry[]> {
  const res = await fetch("/api/mcp/allowlist", { credentials: "same-origin" });
  if (!res.ok) throw new Error(`/api/mcp/allowlist → ${res.status}`);
  const doc: ListResp = await res.json();
  return doc.entries;
}

async function createEntry(payload: {
  server_name: string;
  allowed: boolean;
  notes: string;
}): Promise<Entry> {
  const res = await fetch("/api/mcp/allowlist", {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(`/api/mcp/allowlist POST → ${res.status}`);
  return res.json();
}

async function patchAllowed(id: number, allowed: boolean): Promise<Entry> {
  const res = await fetch(`/api/mcp/allowlist/${id}`, {
    method: "PATCH",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ allowed }),
  });
  if (!res.ok) throw new Error(`/api/mcp/allowlist/${id} PATCH → ${res.status}`);
  return res.json();
}

async function deleteEntry(id: number): Promise<void> {
  const res = await fetch(`/api/mcp/allowlist/${id}`, {
    method: "DELETE",
    credentials: "same-origin",
  });
  if (!res.ok) throw new Error(`/api/mcp/allowlist/${id} DELETE → ${res.status}`);
}

export const Route = createRoute({
  getParentRoute: () => RootRoute,
  path: "/admin/mcp",
  component: McpAllowlistPage,
});

function McpAllowlistPage() {
  const qc = useQueryClient();
  const { data, isLoading, error } = useQuery({
    queryKey: ["admin-mcp-allowlist"],
    queryFn: listEntries,
  });

  const [serverName, setServerName] = useState("");
  const [notes, setNotes] = useState("");

  const create = useMutation({
    mutationFn: createEntry,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["admin-mcp-allowlist"] });
      setServerName("");
      setNotes("");
    },
  });
  const toggle = useMutation({
    mutationFn: ({ id, allowed }: { id: number; allowed: boolean }) =>
      patchAllowed(id, allowed),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin-mcp-allowlist"] }),
  });
  const remove = useMutation({
    mutationFn: deleteEntry,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin-mcp-allowlist"] }),
  });

  return (
    <div className="space-y-4 max-w-3xl">
      <h2 className="text-lg font-semibold">MCP allowlist</h2>
      <p className="text-sm text-zinc-400">
        Policy-only — adding a server here does not proxy traffic.
      </p>

      <div className="flex gap-2 items-end">
        <div className="flex-1">
          <label className="block text-xs uppercase text-zinc-500">server name</label>
          <input
            className="w-full bg-zinc-950 border border-zinc-900 rounded px-2 py-1 text-sm font-mono"
            value={serverName}
            onChange={(e) => setServerName(e.target.value)}
          />
        </div>
        <div className="flex-1">
          <label className="block text-xs uppercase text-zinc-500">notes</label>
          <input
            className="w-full bg-zinc-950 border border-zinc-900 rounded px-2 py-1 text-sm"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
          />
        </div>
        <button
          className="px-3 py-1 bg-zinc-800 hover:bg-zinc-700 rounded text-sm"
          onClick={() =>
            create.mutate({ server_name: serverName, allowed: true, notes })
          }
          disabled={!serverName}
        >
          Add
        </button>
      </div>

      {isLoading ? <div>loading…</div> : null}
      {error ? <div className="text-red-400">{(error as Error).message}</div> : null}

      <ul className="space-y-1">
        {(data ?? []).map((e) => (
          <li
            key={e.id}
            className="flex items-center justify-between border border-zinc-900 rounded px-3 py-2 text-sm"
          >
            <div>
              <span className="font-mono">{e.server_name}</span>
              <span className="ml-2 text-xs px-2 py-0.5 rounded bg-zinc-900 text-zinc-300">
                {e.allowed ? "allowed" : "blocked"}
              </span>
              {e.notes ? (
                <span className="ml-2 text-zinc-500">{e.notes}</span>
              ) : null}
            </div>
            <div className="flex gap-2">
              <button
                className="px-2 py-1 bg-zinc-800 hover:bg-zinc-700 rounded text-xs"
                onClick={() => toggle.mutate({ id: e.id, allowed: !e.allowed })}
              >
                {e.allowed ? "Block" : "Allow"}
              </button>
              <button
                className="px-2 py-1 bg-red-800 hover:bg-red-700 rounded text-xs"
                onClick={() => remove.mutate(e.id)}
              >
                Remove
              </button>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
