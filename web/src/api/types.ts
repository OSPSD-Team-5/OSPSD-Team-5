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

export interface PlanDestination {
  provider: ProviderId;
  id: string | null;
  label: string | null;
  accountId: string | null;
}

export interface TrelloListOption {
  id: string;
  label: string;
}

export interface PlanListItem {
  planId: string;
  assignmentTitle: string;
  revision: number;
  approved: boolean;
  executionStatus: "running" | "succeeded" | "failed" | null;
  updatedAt: number;
}

export type AgentRunStatus =
  | "idle"
  | "working"
  | "awaiting_input"
  | "awaiting_approval"
  | "interrupted"
  | "cancelled";

export interface DraftPlan {
  runId: string;
  planId?: string | null;
  serverRevision?: number | null;
  serverDigest?: string | null;
  serverApproved?: boolean;
  trelloListId?: string | null;
  destinations?: PlanDestination[];
  assignmentTitle: string;
  dropboxPath: string;
  tasks: PlannedTask[];
  events: PlannedEvent[];
}

export interface AgentProgress {
  runId: string;
  turnId: string | null;
  status: AgentRunStatus;
  draft: DraftPlan | null;
  planId: string | null;
  revision: number | null;
  message: string | null;
}

export interface PublishedItemResult {
  id: string;
  provider: ProviderId;
  title: string;
  externalId: string | null;
  url: string | null;
  status: "pending" | "created" | "failed" | "uncertain";
}

export interface PublishOutcome {
  revision: string;
  status: "running" | "succeeded" | "partial_failure";
  failedStep?: WorkflowStep;
  failureCode?: string;
  items: PublishedItemResult[];
  leftovers: Leftover[];
  summaryMarkdown: string;
}

export interface PlanSnapshot {
  draft: DraftPlan;
  execution: PublishOutcome | null;
}

export interface QuickScheduleInput extends ScheduledIssueRequest {
  trello_list_id?: string;
  summary_folder?: string;
}

export interface WhatsLeftItem {
  id: string;
  provider: "trello" | "calendar";
  title: string;
  dueAt: string;
  owner: string | null;
  url: string | null;
  planId?: string;
  assignmentTitle?: string;
}

export interface WhatsLeftResponse {
  cutoffDate: string;
  question: string;
  summary: string;
  items: WhatsLeftItem[];
  unconfirmed: WhatsLeftItem[];
  missingProviders: ("trello" | "calendar")[];
  unavailableProviders: ("trello" | "calendar")[];
}

export type ProgressChatResponse =
  | { status: "awaiting_input"; message: string }
  | { status: "answered"; result: WhatsLeftResponse };
