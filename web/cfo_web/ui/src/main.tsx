import React from "react";
import ReactDOM from "react-dom/client";
import {
  RouterProvider,
  createRouter,
  createBrowserHistory,
} from "@tanstack/react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Route as RootRoute } from "./routes/__root";
import { Route as IndexRoute } from "./routes/index";
import { Route as AdminTelemetryRoute } from "./routes/admin.telemetry";
import { Route as AdminCoworkRoute } from "./routes/admin.cowork";
import { Route as AdminRedactionRoute } from "./routes/admin.redaction";
import { Route as AdminSkillsRoute } from "./routes/admin.skills";
import { Route as AdminMcpRoute } from "./routes/admin.mcp";
import { Route as AdminBrandRoute } from "./routes/admin.brand";
import { Route as AdminUsersRoute } from "./routes/admin.users";
import { Route as AdminAuditLogRoute } from "./routes/admin.audit-log";
import { Route as AdminAgentsRoute } from "./routes/admin.agents";
import { Route as AdminAgentsReleaseRoute } from "./routes/admin.agents.release";
import { Route as AdminMetricsRoute } from "./routes/admin.metrics";
import { Route as MeSkillsRoute } from "./routes/me.skills";
import { Route as MeConnectRoute } from "./routes/me.connect";
import "./index.css";

const routeTree = RootRoute.addChildren([
  IndexRoute,
  AdminTelemetryRoute,
  AdminCoworkRoute,
  AdminRedactionRoute,
  AdminSkillsRoute,
  AdminMcpRoute,
  AdminBrandRoute,
  AdminUsersRoute,
  AdminAuditLogRoute,
  AdminAgentsRoute,
  AdminAgentsReleaseRoute,
  AdminMetricsRoute,
  MeSkillsRoute,
  MeConnectRoute,
]);
const router = createRouter({
  routeTree,
  history: createBrowserHistory(),
});

declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router;
  }
}

const queryClient = new QueryClient({
  defaultOptions: {
    queries: { staleTime: 30_000, refetchOnWindowFocus: false },
  },
});

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </React.StrictMode>,
);
