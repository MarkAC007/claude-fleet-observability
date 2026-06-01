import { createFileRoute, useRouteContext } from "@tanstack/react-router";
import { KpiRow } from "../components/panels/KpiRow";
import { SessionsTable } from "../components/panels/SessionsTable";
import { TokenUsageChart } from "../components/panels/TokenUsageChart";
import { ToolLatency } from "../components/panels/ToolLatency";
import { EditAcceptance } from "../components/panels/EditAcceptance";
import { HookActivity } from "../components/panels/HookActivity";
import { Productivity } from "../components/panels/Productivity";
import type { FilterSpec } from "../lib/api";

export const Route = createFileRoute("/")({
  component: Dashboard,
});

type Ctx = { spec: FilterSpec; role: string };

function Dashboard() {
  const ctx = useRouteContext({ from: "__root__" }) as Ctx;
  const { spec } = ctx;
  return (
    <div className="space-y-6">
      <KpiRow spec={spec} />
      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        <TokenUsageChart spec={spec} />
        <Productivity spec={spec} />
        <ToolLatency spec={spec} />
        <EditAcceptance spec={spec} />
        <HookActivity spec={spec} />
      </div>
      <SessionsTable spec={spec} />
    </div>
  );
}
