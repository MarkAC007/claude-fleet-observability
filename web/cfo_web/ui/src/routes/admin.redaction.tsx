import { createRoute } from "@tanstack/react-router";
import { Route as RootRoute } from "./__root";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

type RedactionRule = {
  id: number;
  surface: "cowork" | "claude_code" | "both";
  action: "drop" | "hash" | "redact" | "sample";
  target_attr: string;
  pattern: string | null;
  active: boolean;
};

const LIST = "/api/admin/redaction/rules";
const PREVIEW = "/api/admin/redaction/preview";
const APPLY = "/api/admin/redaction/apply";

async function fetchRules(): Promise<{ rules: RedactionRule[] }> {
  const res = await fetch(LIST, { credentials: "same-origin" });
  if (!res.ok) throw new Error(`${LIST} → ${res.status}`);
  return res.json();
}

async function fetchPreview(): Promise<string> {
  const res = await fetch(PREVIEW, { credentials: "same-origin" });
  if (!res.ok) throw new Error(`${PREVIEW} → ${res.status}`);
  return res.text();
}

async function createRule(rule: Omit<RedactionRule, "id" | "active">) {
  const res = await fetch(LIST, {
    method: "POST",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(rule),
  });
  if (!res.ok) throw new Error(`${LIST} POST → ${res.status}`);
  return res.json() as Promise<RedactionRule>;
}

async function deleteRule(id: number) {
  const res = await fetch(`${LIST}/${id}`, {
    method: "DELETE",
    credentials: "same-origin",
  });
  if (!res.ok) throw new Error(`${LIST}/${id} DELETE → ${res.status}`);
}

async function apply(): Promise<{ sha256: string; pending_restart: boolean }> {
  const res = await fetch(APPLY, { method: "POST", credentials: "same-origin" });
  if (!res.ok) throw new Error(`${APPLY} → ${res.status}`);
  return res.json();
}

export const Route = createRoute({
  getParentRoute: () => RootRoute,
  path: "/admin/redaction",
  component: RedactionPage,
});

function RedactionPage() {
  const qc = useQueryClient();
  const rules = useQuery({ queryKey: ["admin-redaction-rules"], queryFn: fetchRules });
  const preview = useQuery({ queryKey: ["admin-redaction-preview"], queryFn: fetchPreview });

  const [form, setForm] = useState({
    surface: "cowork" as RedactionRule["surface"],
    action: "drop" as RedactionRule["action"],
    target_attr: "",
    pattern: "",
  });

  const create = useMutation({
    mutationFn: () =>
      createRule({
        surface: form.surface,
        action: form.action,
        target_attr: form.target_attr,
        pattern: form.pattern || null,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["admin-redaction-rules"] });
      qc.invalidateQueries({ queryKey: ["admin-redaction-preview"] });
      setForm({ ...form, target_attr: "", pattern: "" });
    },
  });

  const del = useMutation({
    mutationFn: (id: number) => deleteRule(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["admin-redaction-rules"] });
      qc.invalidateQueries({ queryKey: ["admin-redaction-preview"] });
    },
  });

  const [applyResult, setApplyResult] = useState<{ sha256: string } | null>(null);
  const doApply = useMutation({
    mutationFn: apply,
    onSuccess: (r) => setApplyResult({ sha256: r.sha256 }),
  });

  return (
    <div className="space-y-6 max-w-4xl">
      <h2 className="text-lg font-semibold">Collector redaction</h2>
      <p className="text-sm text-zinc-400">
        Server-side redaction for ingested OTel data (DESIGN §9). Cowork has no
        user-side OTEL_LOG_* toggles — this is the only place to gate Cowork
        content.
      </p>

      <fieldset className="border border-zinc-800 rounded p-4 space-y-3">
        <legend className="text-xs uppercase text-zinc-500 px-2">Add rule</legend>
        <div className="flex flex-wrap gap-2 items-end">
          <label className="text-sm">
            Surface
            <select
              className="block bg-zinc-900 rounded px-3 py-1 text-sm mt-1"
              value={form.surface}
              onChange={(e) =>
                setForm({ ...form, surface: e.target.value as RedactionRule["surface"] })
              }
            >
              <option value="cowork">cowork</option>
              <option value="claude_code">claude_code</option>
              <option value="both">both</option>
            </select>
          </label>
          <label className="text-sm">
            Action
            <select
              className="block bg-zinc-900 rounded px-3 py-1 text-sm mt-1"
              value={form.action}
              onChange={(e) =>
                setForm({ ...form, action: e.target.value as RedactionRule["action"] })
              }
            >
              <option value="drop">drop</option>
              <option value="hash">hash</option>
              <option value="redact">redact</option>
              <option value="sample">sample</option>
            </select>
          </label>
          <label className="text-sm flex-1">
            Target attribute
            <input
              className="block w-full bg-zinc-900 rounded px-3 py-1 text-sm font-mono mt-1"
              value={form.target_attr}
              placeholder="prompt"
              onChange={(e) => setForm({ ...form, target_attr: e.target.value })}
            />
          </label>
          <label className="text-sm flex-1">
            Pattern (redact only)
            <input
              className="block w-full bg-zinc-900 rounded px-3 py-1 text-sm font-mono mt-1"
              value={form.pattern}
              placeholder="\\b\\d{3}-\\d{2}-\\d{4}\\b"
              onChange={(e) => setForm({ ...form, pattern: e.target.value })}
            />
          </label>
          <button
            type="button"
            className="bg-zinc-100 text-zinc-900 px-4 py-1 rounded text-sm"
            disabled={!form.target_attr || create.isPending}
            onClick={() => create.mutate()}
          >
            Add
          </button>
        </div>
      </fieldset>

      <div className="border border-zinc-800 rounded">
        <div className="px-4 py-2 text-xs uppercase text-zinc-500 border-b border-zinc-800">
          Active rules
        </div>
        <ul className="divide-y divide-zinc-900">
          {(rules.data?.rules || []).map((r) => (
            <li key={r.id} className="px-4 py-2 flex items-center gap-3 text-sm">
              <code className="font-mono w-24 text-zinc-400">{r.surface}</code>
              <code className="font-mono w-16 text-zinc-400">{r.action}</code>
              <code className="font-mono flex-1">{r.target_attr}</code>
              {r.pattern && (
                <code className="font-mono text-xs text-zinc-500 truncate max-w-xs">
                  {r.pattern}
                </code>
              )}
              <button
                type="button"
                className="text-xs border border-zinc-800 rounded px-2 py-1 hover:bg-zinc-900"
                onClick={() => del.mutate(r.id)}
              >
                delete
              </button>
            </li>
          ))}
          {(rules.data?.rules || []).length === 0 && (
            <li className="px-4 py-3 text-xs text-zinc-500">no active rules</li>
          )}
        </ul>
      </div>

      <fieldset className="border border-zinc-800 rounded p-4 space-y-3">
        <legend className="text-xs uppercase text-zinc-500 px-2">Preview</legend>
        <pre className="bg-zinc-900 rounded p-3 text-xs font-mono overflow-x-auto whitespace-pre">
          {preview.data || "loading…"}
        </pre>
        <div className="flex items-center gap-3">
          <button
            type="button"
            className="bg-zinc-100 text-zinc-900 px-4 py-1 rounded text-sm"
            onClick={() => doApply.mutate()}
            disabled={doApply.isPending}
          >
            {doApply.isPending ? "applying…" : "Apply changes"}
          </button>
          {applyResult && (
            <span className="text-xs text-amber-400">
              applied · sha256 {applyResult.sha256.slice(0, 12)} · restart cfo-otel-collector to activate
            </span>
          )}
        </div>
      </fieldset>
    </div>
  );
}
