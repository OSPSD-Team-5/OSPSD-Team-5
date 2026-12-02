import type { components } from "@/api/generated";
import type { Leftover, WorkflowStep } from "@/lib/errors";

export type ScheduledIssueRequest = components["schemas"]["ScheduledIssueRequest"];
export type ScheduledIssueResponse = components["schemas"]["ScheduledIssue"];
export type WorkflowErrorResponse = components["schemas"]["WorkflowErrorResponse"];

export type ProviderId = "calendar" | "trello" | "dropbox";
export type ConnectionStatus = "disconnected" | "connected" | "reconnect_required";
export type ProviderRevocationResult = "revoked" | "unconfirmed" | "not_connected";

export interface ProviderConnection {
  provider: ProviderId;
  status: ConnectionStatus;
  accountLabel: string | null;
  targetLabel: string | null;
}

export interface DisconnectResult {
  status: "disconnected";
  providerRevocation: ProviderRevocationResult;
}

export interface SessionState {
  authenticated: boolean;
  user: {
    id: string;
    displayName: string;
    email: string;
  } | null;
  csrfToken: string | null;
  connections: ProviderConnection[];
}

export interface PlannedTask {
  id: string;
  title: string;
  owner: string;
  dueDate: string;
}

export interface PlannedEvent {
  id: string;
  title: string;
  start: string;
  end: string;
}

export interface DraftPlan {
  runId: string;
  assignmentTitle: string;
  dropboxPath: string;
  tasks: PlannedTask[];
  events: PlannedEvent[];
}

export interface PublishedItemResult {
  id: string;
  provider: ProviderId;
  title: string;
  externalId: string | null;
  url: string | null;
  status: "created" | "failed" | "uncertain";
}

export interface PublishOutcome {
  revision: string;
  status: "succeeded" | "partial_failure";
  failedStep?: WorkflowStep;
  items: PublishedItemResult[];
  leftovers: Leftover[];
  summaryMarkdown: string;
}

export interface WhatsLeftItem {
  id: string;
  provider: "trello" | "calendar";
  title: string;
  dueAt: string;
  owner: string | null;
  url: string | null;
}

export interface WhatsLeftResponse {
  cutoffDate: string;
  question: string;
  summary: string;
  items: WhatsLeftItem[];
  missingProviders: ("trello" | "calendar")[];
}
