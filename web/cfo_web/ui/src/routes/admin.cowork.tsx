import { createRoute } from "@tanstack/react-router";
import { Route as RootRoute } from "./__root";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

type CoworkConfig = {
  endpoint: string;
  protocol: string;
  headers: string;
  resource_attributes: string;
};

const ENDPOINT = "/api/admin/cowork-config";

async function fetchCowork(): Promise<CoworkConfig> {
  const res = await fetch(ENDPOINT, { credentials: "same-origin" });
  if (!res.ok) throw new Error(`${ENDPOINT} → ${res.status}`);
  return res.json();
}

export const Route = createRoute({
  getParentRoute: () => RootRoute,
  path: "/admin/cowork",
  component: CoworkConfigPage,
});

function CopyRow({ label, value }: { label: string; value: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="space-y-1">
      <div className="text-xs uppercase text-zinc-500">{label}</div>
      <div className="flex items-center gap-2">
        <code className="flex-1 bg-zinc-900 rounded px-3 py-2 text-xs font-mono break-all">
          {value || "(unset)"}
        </code>
        <button
          type="button"
          className="text-xs border border-zinc-800 rounded px-2 py-1 hover:bg-zinc-900"
          onClick={async () => {
            await navigator.clipboard.writeText(value);
            setCopied(true);
            setTimeout(() => setCopied(false), 1200);
          }}
        >
          {copied ? "copied" : "copy"}
        </button>
      </div>
    </div>
  );
}

function CoworkConfigPage() {
  const { data, isLoading, error } = useQuery({
    queryKey: ["admin-cowork-config"],
    queryFn: fetchCowork,
  });
  if (isLoading || !data) return <div>loading…</div>;
  if (error) return <div className="text-red-400">{(error as Error).message}</div>;
  return (
    <div className="space-y-4 max-w-3xl">
      <h2 className="text-lg font-semibold">Cowork OTLP — copy-paste config</h2>
      <p className="text-sm text-zinc-400">
        Paste these into Anthropic admin console → Cowork → Monitoring. The four
        fields match the Cowork console exactly. <code>team</code> is intentionally
        omitted from resource attributes; per-user team comes from the Postgres
        join.
      </p>
      <div className="space-y-3 border border-zinc-800 rounded p-4">
        <CopyRow label="OTLP endpoint" value={data.endpoint} />
        <CopyRow label="OTLP protocol" value={data.protocol} />
        <CopyRow label="OTLP headers" value={data.headers} />
        <CopyRow label="Resource attributes" value={data.resource_attributes} />
      </div>
    </div>
  );
}
