import { createRootRoute, createRoute, createRouter, type AnyRouter } from "@tanstack/react-router";

import { AppShell } from "@/components/shell";
import { ConnectionsScreen } from "@/screens/connections-screen";
import { PlanScreen } from "@/screens/plan-screen";
import { WhatsLeftScreen } from "@/screens/whats-left-screen";
import { WorkflowScreen } from "@/screens/workflow-screen";

const rootRoute = createRootRoute({
  component: AppShell,
});

const planRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/",
  component: PlanScreen,
});

const workflowRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/workflow",
  component: WorkflowScreen,
});

const whatsLeftRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/whats-left",
  component: WhatsLeftScreen,
});

const connectionsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/connections",
  component: ConnectionsScreen,
});

const routeTree = rootRoute.addChildren([
  planRoute,
  workflowRoute,
  whatsLeftRoute,
  connectionsRoute,
]);

export function buildRouter(): AnyRouter {
  return createRouter({
    routeTree,
    defaultPreload: "intent",
  });
}

export const router = buildRouter();
