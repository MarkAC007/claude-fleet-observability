import { createRoute } from "@tanstack/react-router";
import { Route as RootRoute } from "./__root";
import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";

type AuditRow = {
  id: number;
  actor_user_id: number | null;
  action: string;
  target_type: string | null;
  target_id: string | null;
  before_json: unknown;
  after_json: unknown;
  at: string;
};

type AuditPage = {
  rows: AuditRow[];
  total: number;
  limit: number;
  offset: number;
  filters: Record<string, string | number>;
};

type Filters = {
  actor_user_id: string;
  action: string;
  action_prefix: string;
  target_type: string;
  target_id: string;
  since: string;
  until: string;
};

const EMPTY: Filters = {
  actor_user_id: "",
  action: "",
  action_prefix: "",
  target_type: "",
  target_id: "",
  since: "",
  until: "",
};

const PAGE = 100;

function buildQuery(f: Filters, limit: number, offset: number, format?: "csv" | "json"): string {
  const p = new URLSearchParams();
  if (f.actor_user_id) p.set("actor_user_id", f.actor_user_id);
  if (f.action) p.set("action", f.action);
  if (f.action_prefix) p.set("action_prefix", f.action_prefix);
  if (f.target_type) p.set("target_type", f.target_type);
  if (f.target_id) p.set("target_id", f.target_id);
  if (f.since) p.set("since", f.since);
  if (f.until) p.set("until", f.until);
  p.set("limit", String(limit));
  p.set("offset", String(offset));
  if (format) p.set("format", format);
  return p.toString();
}

async function fetchPage(f: Filters, limit: number, offset: number): Promise<AuditPage> {
  const url = `/api/audit-log?${buildQuery(f, limit, offset)}`;
  const res = await fetch(url, { credentials: "same-origin" });
  if (!res.ok) throw new Error(`${url} → ${res.status}`);
  return res.json();
}

export const Route = createRoute({
  getParentRoute: () => RootRoute,
  path: "/admin/audit-log",
  component: AuditLogPage,
});

function AuditLogPage() {
  const [draft, setDraft] = useState<Filters>(EMPTY);
  const [applied, setApplied] = useState<Filters>(EMPTY);
  const [offset, setOffset] = useState(0);

  const { data, isLoading, error } = useQuery({
    queryKey: ["admin-audit-log", applied, offset],
    queryFn: () => fetchPage(applied, PAGE, offset),
  });

  const exportCsvHref = useMemo(
    () => `/api/audit-log?${buildQuery(applied, PAGE, offset, "csv")}`,
    [applied, offset],
  );
  const exportJsonHref = useMemo(
    () => `/api/audit-log?${buildQuery(applied, PAGE, offset, "json")}`,
    [applied, offset],
  );

  function onApply(e: React.FormEvent) {
    e.preventDefault();
    setOffset(0);
    setApplied(draft);
  }

  function onReset() {
    setDraft(EMPTY);
    setApplied(EMPTY);
    setOffset(0);
  }

  return (
    <div className="p-4 space-y-4">
      <h1 className="text-2xl font-semibold">Audit log</h1>
      <p className="text-sm text-gray-600">
        Every admin action — approve/deprecate skill, edit MCP allowlist, change
        redaction config, edit brand, issue/revoke cc-agent token, change a
        user's role — is captured here. Retained forever per DESIGN §9.
      </p>

      <form onSubmit={onApply} className="grid grid-cols-2 gap-2 max-w-3xl">
        <label className="flex flex-col text-sm">
          actor_user_id
          <input
            className="border rounded px-2 py-1"
            value={draft.actor_user_id}
            onChange={(e) => setDraft({ ...draft, actor_user_id: e.target.value })}
          />
        </label>
        <label className="flex flex-col text-sm">
          action (exact)
          <input
            className="border rounded px-2 py-1"
            value={draft.action}
            onChange={(e) => setDraft({ ...draft, action: e.target.value })}
          />
        </label>
        <label className="flex flex-col text-sm">
          action_prefix
          <input
            className="border rounded px-2 py-1"
            value={draft.action_prefix}
            onChange={(e) => setDraft({ ...draft, action_prefix: e.target.value })}
          />
        </label>
        <label className="flex flex-col text-sm">
          target_type
          <input
            className="border rounded px-2 py-1"
            value={draft.target_type}
            onChange={(e) => setDraft({ ...draft, target_type: e.target.value })}
          />
        </label>
        <label className="flex flex-col text-sm">
          target_id
          <input
            className="border rounded px-2 py-1"
            value={draft.target_id}
            onChange={(e) => setDraft({ ...draft, target_id: e.target.value })}
          />
        </label>
        <label className="flex flex-col text-sm">
          since (ISO 8601)
          <input
            className="border rounded px-2 py-1"
            placeholder="2026-06-01T00:00:00Z"
            value={draft.since}
            onChange={(e) => setDraft({ ...draft, since: e.target.value })}
          />
        </label>
        <label className="flex flex-col text-sm">
          until (ISO 8601)
          <input
            className="border rounded px-2 py-1"
            placeholder="2026-06-30T23:59:59Z"
            value={draft.until}
            onChange={(e) => setDraft({ ...draft, until: e.target.value })}
          />
        </label>

        <div className="flex gap-2 items-end col-span-2">
          <button type="submit" className="px-3 py-1 bg-blue-600 text-white rounded">
            Apply
          </button>
          <button type="button" onClick={onReset} className="px-3 py-1 border rounded">
            Reset
          </button>
          <a
            href={exportCsvHref}
            download="audit-log.csv"
            className="px-3 py-1 border rounded text-sm"
          >
            Export CSV
          </a>
          <a
            href={exportJsonHref}
            download="audit-log.json"
            className="px-3 py-1 border rounded text-sm"
          >
            Export JSON
          </a>
        </div>
      </form>

      {isLoading && <p>Loading…</p>}
      {error && <p className="text-red-600">{String(error)}</p>}
      {data && (
        <>
          <p className="text-sm text-gray-600">
            {data.total} rows total · showing {data.rows.length} starting at offset {data.offset}
          </p>
          <table className="text-sm border w-full">
            <thead className="bg-gray-100">
              <tr>
                <th className="border px-2 py-1">id</th>
                <th className="border px-2 py-1">at</th>
                <th className="border px-2 py-1">actor</th>
                <th className="border px-2 py-1">action</th>
                <th className="border px-2 py-1">target_type</th>
                <th className="border px-2 py-1">target_id</th>
                <th className="border px-2 py-1">before</th>
                <th className="border px-2 py-1">after</th>
              </tr>
            </thead>
            <tbody>
              {data.rows.map((r) => (
                <tr key={r.id}>
                  <td className="border px-2 py-1 font-mono">{r.id}</td>
                  <td className="border px-2 py-1 font-mono">{r.at}</td>
                  <td className="border px-2 py-1 font-mono">{r.actor_user_id ?? "—"}</td>
                  <td className="border px-2 py-1 font-mono">{r.action}</td>
                  <td className="border px-2 py-1 font-mono">{r.target_type ?? "—"}</td>
                  <td className="border px-2 py-1 font-mono">{r.target_id ?? "—"}</td>
                  <td className="border px-2 py-1 font-mono">
                    {r.before_json === null ? "—" : JSON.stringify(r.before_json)}
                  </td>
                  <td className="border px-2 py-1 font-mono">
                    {r.after_json === null ? "—" : JSON.stringify(r.after_json)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => setOffset(Math.max(0, offset - PAGE))}
              disabled={offset === 0}
              className="px-3 py-1 border rounded disabled:opacity-40"
            >
              Prev
            </button>
            <button
              type="button"
              onClick={() => setOffset(offset + PAGE)}
              disabled={offset + data.rows.length >= data.total}
              className="px-3 py-1 border rounded disabled:opacity-40"
            >
              Next
            </button>
          </div>
        </>
      )}
    </div>
  );
}
