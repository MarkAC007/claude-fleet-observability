import { createRoute } from "@tanstack/react-router";
import { Route as RootRoute, useDashboardContext } from "./__root";
import { KpiRow } from "../components/panels/KpiRow";
import { SessionsTable } from "../components/panels/SessionsTable";
import { TokenUsageChart } from "../components/panels/TokenUsageChart";
import { ToolLatency } from "../components/panels/ToolLatency";
import { EditAcceptance } from "../components/panels/EditAcceptance";
import { HookActivity } from "../components/panels/HookActivity";
import { CostPanel } from "../components/panels/CostPanel";
import { ErrorsPanel } from "../components/panels/ErrorsPanel";
import { SkillsPanel } from "../components/panels/SkillsPanel";
import { PluginsPanel } from "../components/panels/PluginsPanel";
import { SubagentsPanel } from "../components/panels/SubagentsPanel";
import { ModelsPanel } from "../components/panels/ModelsPanel";

export const Route = createRoute({
  getParentRoute: () => RootRoute,
  path: "/",
  component: Dashboard,
});

function Dashboard() {
  const { spec } = useDashboardContext();
  return (
    <div className="space-y-6">
      <KpiRow spec={spec} />
      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        <TokenUsageChart spec={spec} />
        <CostPanel spec={spec} />
        <ModelsPanel spec={spec} />
        <SkillsPanel spec={spec} />
        <PluginsPanel spec={spec} />
        <ToolLatency spec={spec} />
        <SubagentsPanel spec={spec} />
        <EditAcceptance spec={spec} />
        <ErrorsPanel spec={spec} />
        <HookActivity spec={spec} />
      </div>
      <SessionsTable spec={spec} />
    </div>
  );
}
