import {
  createRootRoute,
  Outlet,
  Link,
} from "@tanstack/react-router";
import { useState } from "react";
import type { FilterSpec, Role } from "../lib/api";
import { readRoleFromCookieOrFallback } from "../lib/api";

export const Route = createRootRoute({
  component: RootShell,
});

function FilterBar({
  role,
  spec,
  onChange,
}: {
  role: Role;
  spec: FilterSpec;
  onChange: (s: FilterSpec) => void;
}) {
  if (role !== "admin") return null;
  return (
    <div className="flex items-center gap-3 px-6 py-3 border-b border-zinc-900">
      <input
        className="bg-zinc-900 rounded px-3 py-1 text-sm font-mono"
        placeholder="user (email or acc_…)"
        value={spec.user || ""}
        onChange={(e) => onChange({ ...spec, user: e.target.value })}
      />
      <input
        className="bg-zinc-900 rounded px-3 py-1 text-sm font-mono"
        placeholder="team"
        value={spec.team || ""}
        onChange={(e) => onChange({ ...spec, team: e.target.value })}
      />
      <select
        className="bg-zinc-900 rounded px-3 py-1 text-sm"
        value={spec.range || "30d"}
        onChange={(e) => onChange({ ...spec, range: e.target.value })}
      >
        <option value="today">today</option>
        <option value="7d">7d</option>
        <option value="30d">30d</option>
        <option value="90d">90d</option>
      </select>
    </div>
  );
}

function RootShell() {
  const role = readRoleFromCookieOrFallback();
  const [spec, setSpec] = useState<FilterSpec>({});
  return (
    <div className="min-h-screen">
      <header className="border-b border-zinc-900">
        <div className="px-6 py-3 flex items-center justify-between">
          <Link to="/" className="font-semibold tracking-tight">
            claude-fleet-observability
          </Link>
          <div className="text-xs uppercase text-zinc-500">
            {role === "admin" ? "fleet" : "self"}
          </div>
        </div>
      </header>
      <FilterBar role={role} spec={spec} onChange={setSpec} />
      <main className="px-6 py-6">
        <Outlet context={{ spec, role }} />
      </main>
    </div>
  );
}
