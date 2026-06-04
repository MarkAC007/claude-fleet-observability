import {
  createRootRoute,
  Outlet,
  Link,
  useRouterState,
} from "@tanstack/react-router";
import { createContext, useContext, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import type { FilterSpec, Role } from "../lib/api";
import { readRoleFromCookieOrFallback } from "../lib/api";

interface MeResponse {
  id: number;
  email: string;
  display_name: string;
  role: Role;
}

async function fetchMe(): Promise<MeResponse | null> {
  const r = await fetch("/api/me", { credentials: "same-origin" });
  if (!r.ok) return null;
  return r.json();
}

// React context for child routes that need the live filter spec + role.
// TanStack Router's `<Outlet context={...} />` prop is for a different
// mechanism than `useRouteContext` (which reads route-config context, not
// runtime props) — using a plain React context avoids that confusion.
interface DashboardContext {
  spec: FilterSpec;
  setSpec: (s: FilterSpec) => void;
  role: Role;
}
const Ctx = createContext<DashboardContext | null>(null);

export function useDashboardContext(): DashboardContext {
  const v = useContext(Ctx);
  if (!v) throw new Error("useDashboardContext outside RootShell");
  return v;
}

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
      <TeamFilter
        value={spec.team || ""}
        onChange={(team) => onChange({ ...spec, team })}
      />
      <HostFilter
        value={spec.host || ""}
        onChange={(host) => onChange({ ...spec, host })}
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

function TeamFilter({
  value,
  onChange,
}: {
  value: string;
  onChange: (team: string) => void;
}) {
  // PR #3: team now resolves through the admin-managed users.team
  // column on the backend, so the dropdown surfaces whatever tags the
  // admin has actually applied — no more guessing whether the team
  // tag exists in the data.
  const q = useQuery({
    queryKey: ["teams"],
    queryFn: async () => {
      const r = await fetch("/api/users/teams", {
        credentials: "same-origin",
      });
      if (!r.ok) throw new Error(`/api/users/teams → ${r.status}`);
      return (await r.json()) as { teams: string[] };
    },
    staleTime: 60_000,
  });
  const teams = q.data?.teams ?? [];
  return (
    <select
      className="bg-zinc-900 rounded px-3 py-1 text-sm font-mono"
      value={value}
      onChange={(e) => onChange(e.target.value)}
      aria-label="Filter by team"
    >
      <option value="">all teams</option>
      {teams.map((t) => (
        <option key={t} value={t}>
          {t}
        </option>
      ))}
    </select>
  );
}

function HostFilter({
  value,
  onChange,
}: {
  value: string;
  onChange: (host: string) => void;
}) {
  const q = useQuery({
    queryKey: ["filters/hosts"],
    queryFn: async () => {
      const r = await fetch("/api/filters/hosts", { credentials: "same-origin" });
      if (!r.ok) throw new Error(`/api/filters/hosts → ${r.status}`);
      return (await r.json()) as { hosts: string[] };
    },
    staleTime: 60_000,
  });
  const hosts = q.data?.hosts ?? [];
  return (
    <select
      className="bg-zinc-900 rounded px-3 py-1 text-sm font-mono"
      value={value}
      onChange={(e) => onChange(e.target.value)}
      aria-label="Filter by host"
    >
      <option value="">all hosts</option>
      {hosts.map((h) => (
        <option key={h} value={h}>
          {h}
        </option>
      ))}
    </select>
  );
}

function AdminNav({ role }: { role: Role }) {
  if (role !== "admin") return null;
  return (
    <nav className="flex items-center gap-4 px-6 py-2 border-b border-zinc-900 text-xs uppercase tracking-wide text-zinc-500">
      <Link to="/admin/telemetry" className="hover:text-zinc-200">
        Telemetry settings
      </Link>
      <Link to="/admin/cowork" className="hover:text-zinc-200">
        Cowork OTLP
      </Link>
      <Link to="/admin/redaction" className="hover:text-zinc-200">
        Redaction
      </Link>
      <Link to="/admin/skills" className="hover:text-zinc-200">
        Skills
      </Link>
      <Link to="/admin/mcp" className="hover:text-zinc-200">
        MCP allowlist
      </Link>
      <Link to="/admin/brand" className="hover:text-zinc-200">
        Brand
      </Link>
      <Link to="/admin/users" className="hover:text-zinc-200">
        Users
      </Link>
      <Link to="/admin/audit-log" className="hover:text-zinc-200">
        Audit log
      </Link>
      <Link to="/admin/metrics" className="hover:text-zinc-200">
        Metrics
      </Link>
    </nav>
  );
}

function CatalogNav({ role }: { role: Role }) {
  if (role !== "admin" && role !== "member" && role !== "viewer") return null;
  return (
    <nav className="flex items-center gap-4 px-6 py-2 border-b border-zinc-900 text-xs uppercase tracking-wide text-zinc-500">
      <Link to="/me/skills" className="hover:text-zinc-200">
        My skills
      </Link>
    </nav>
  );
}

function RootShell() {
  const meQ = useQuery({ queryKey: ["me"], queryFn: fetchMe, staleTime: 60_000 });
  const role: Role = meQ.data?.role ?? readRoleFromCookieOrFallback();
  const [spec, setSpec] = useState<FilterSpec>({});
  const routerState = useRouterState();
  const pathname = routerState.location.pathname;
  const onAdminRoute = pathname.startsWith("/admin");
  const onMeRoute = pathname.startsWith("/me");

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
      <AdminNav role={role} />
      <CatalogNav role={role} />
      {!onAdminRoute && !onMeRoute && (
        <FilterBar role={role} spec={spec} onChange={setSpec} />
      )}
      <Ctx.Provider value={{ spec, setSpec, role }}>
        <main className="px-6 py-6">
          <Outlet />
        </main>
      </Ctx.Provider>
    </div>
  );
}
