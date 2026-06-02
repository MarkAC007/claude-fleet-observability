import { createRoute } from "@tanstack/react-router";
import { Route as RootRoute } from "./__root";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, useEffect } from "react";

type TelemetrySettings = {
  log_user_prompts: boolean;
  log_tool_details: boolean;
  log_tool_content: boolean;
  otlp_endpoint: string;
  otlp_protocol: string;
  otlp_headers: string;
};

const ENDPOINT = "/api/admin/telemetry-settings";

async function fetchSettings(): Promise<TelemetrySettings> {
  const res = await fetch(ENDPOINT, { credentials: "same-origin" });
  if (!res.ok) throw new Error(`${ENDPOINT} → ${res.status}`);
  return res.json();
}

async function putSettings(s: TelemetrySettings): Promise<TelemetrySettings> {
  const res = await fetch(ENDPOINT, {
    method: "PUT",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(s),
  });
  if (!res.ok) throw new Error(`${ENDPOINT} PUT → ${res.status}`);
  return res.json();
}

export const Route = createRoute({
  getParentRoute: () => RootRoute,
  path: "/admin/telemetry",
  component: TelemetrySettingsPage,
});

function TelemetrySettingsPage() {
  const qc = useQueryClient();
  const { data, isLoading, error } = useQuery({
    queryKey: ["admin-telemetry-settings"],
    queryFn: fetchSettings,
  });
  const [form, setForm] = useState<TelemetrySettings | null>(null);
  useEffect(() => {
    if (data) setForm(data);
  }, [data]);

  const save = useMutation({
    mutationFn: putSettings,
    onSuccess: (updated) => {
      qc.setQueryData(["admin-telemetry-settings"], updated);
    },
  });

  if (isLoading || form === null) return <div>loading…</div>;
  if (error) return <div className="text-red-400">{(error as Error).message}</div>;

  return (
    <div className="space-y-6 max-w-3xl">
      <h2 className="text-lg font-semibold">Telemetry settings</h2>
      <p className="text-sm text-zinc-400">
        Source of truth for the generated managed-settings.json. Changes flip the
        Claude Code OTEL_LOG_* flags + OTLP destination — distribute by re-pushing
        the JSON blob or running the install script on user machines.
      </p>

      <fieldset className="border border-zinc-800 rounded p-4 space-y-3">
        <legend className="text-xs uppercase text-zinc-500 px-2">Content logging (off by default)</legend>
        {(
          [
            ["log_user_prompts", "Log user prompts"],
            ["log_tool_details", "Log tool input args"],
            ["log_tool_content", "Log tool input/output content"],
          ] as const
        ).map(([key, label]) => (
          <label key={key} className="flex items-center gap-3 text-sm">
            <input
              type="checkbox"
              checked={form[key]}
              onChange={(e) => setForm({ ...form, [key]: e.target.checked })}
            />
            {label}
          </label>
        ))}
      </fieldset>

      <fieldset className="border border-zinc-800 rounded p-4 space-y-3">
        <legend className="text-xs uppercase text-zinc-500 px-2">OTLP destination</legend>
        <label className="block text-sm">
          Endpoint
          <input
            className="block w-full bg-zinc-900 rounded px-3 py-1 text-sm font-mono mt-1"
            value={form.otlp_endpoint}
            onChange={(e) => setForm({ ...form, otlp_endpoint: e.target.value })}
          />
        </label>
        <label className="block text-sm">
          Protocol
          <select
            className="block bg-zinc-900 rounded px-3 py-1 text-sm mt-1"
            value={form.otlp_protocol}
            onChange={(e) => setForm({ ...form, otlp_protocol: e.target.value })}
          >
            <option value="grpc">grpc</option>
            <option value="http/json">http/json</option>
            <option value="http/protobuf">http/protobuf</option>
          </select>
        </label>
        <label className="block text-sm">
          Headers
          <input
            className="block w-full bg-zinc-900 rounded px-3 py-1 text-sm font-mono mt-1"
            value={form.otlp_headers}
            placeholder="Authorization=Bearer …"
            onChange={(e) => setForm({ ...form, otlp_headers: e.target.value })}
          />
          <p className="text-xs text-zinc-500 mt-1">
            Contains a secret — the generated managed-settings.json must be
            distributed via secure channel.
          </p>
        </label>
      </fieldset>

      <div className="flex items-center gap-3">
        <button
          type="button"
          className="bg-zinc-100 text-zinc-900 px-4 py-1 rounded text-sm"
          onClick={() => form && save.mutate(form)}
          disabled={save.isPending}
        >
          {save.isPending ? "saving…" : "Save settings"}
        </button>
        {save.isError && (
          <span className="text-red-400 text-xs">{(save.error as Error).message}</span>
        )}
        {save.isSuccess && <span className="text-emerald-400 text-xs">saved</span>}
      </div>

      <fieldset className="border border-zinc-800 rounded p-4 space-y-3">
        <legend className="text-xs uppercase text-zinc-500 px-2">Distribute managed-settings.json</legend>
        <div className="flex flex-wrap gap-2">
          {(["macos", "linux", "windows"] as const).map((os) => (
            <a
              key={os}
              className="text-sm border border-zinc-800 rounded px-3 py-1 hover:bg-zinc-900"
              href={`/api/admin/managed-settings/download?os=${os}`}
            >
              Download for {os}
            </a>
          ))}
        </div>
        <div className="flex flex-wrap gap-2">
          {(["macos", "linux", "windows"] as const).map((os) => (
            <a
              key={os}
              className="text-sm border border-zinc-800 rounded px-3 py-1 hover:bg-zinc-900"
              href={`/api/admin/managed-settings/install-script?os=${os}`}
            >
              Install script ({os})
            </a>
          ))}
        </div>
        <p className="text-xs text-zinc-500">
          cc-agent reconciler URL: <code className="font-mono">/api/admin/managed-settings.json</code>
        </p>
      </fieldset>
    </div>
  );
}
