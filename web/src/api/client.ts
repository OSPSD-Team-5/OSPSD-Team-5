import createClient from "openapi-fetch";

import type { components, paths } from "@/api/generated";
import type {
  AgentProgress,
  AgentRunStatus,
  DisconnectResult,
  DraftPlan,
  PlanListItem,
  PlanSnapshot,
  ProgressChatResponse,
  ProviderId,
  PublishedItemResult,
  PublishOutcome,
  QuickScheduleInput,
  ScheduledIssueResponse,
  SessionState,
  TrelloListOption,
  WhatsLeftItem,
  WhatsLeftResponse,
} from "@/api/types";
import { mapApiError, type Leftover, type MappedUiError, type WorkflowStep } from "@/lib/errors";
import { getBrowserTimeZone, normalizeSummaryFolder } from "@/lib/utils";

type ApiPlanView = components["schemas"]["PlanView"];
type ApiPlanExecution = components["schemas"]["PlanExecution"];
type ApiRemainingItem = components["schemas"]["RemainingItem"];

export class KickoffApiError extends Error {
  readonly uiError: MappedUiError;

  constructor(uiError: MappedUiError) {
    super(uiError.title);
    this.name = "KickoffApiError";
    this.uiError = uiError;
  }
}

let csrfToken: string | null = null;

export function setCsrfToken(token: string | null): void {
  csrfToken = token;
}

export function getCsrfToken(): string | null {
  return csrfToken;
}

const rawClient = createClient<paths>({
  baseUrl: typeof window === "undefined" ? "" : window.location.origin,
  credentials: "include",
  fetch: (input: Request) => globalThis.fetch(input),
});

function buildWriteHeaders(): Record<string, string> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (csrfToken) headers["X-CSRF-Token"] = csrfToken;
  return headers;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function parseLeftovers(raw: unknown): Leftover[] {
  if (!Array.isArray(raw)) return [];
  const items: Leftover[] = [];
  for (const entry of raw) {
    if (!isRecord(entry)) continue;
    const kind = entry.kind;
    const state = entry.state;
    if (
      (kind === "issue" || kind === "event" || kind === "summary") &&
      (state === "created" || state === "uncertain")
    ) {
      items.push({
        kind,
        state,
        id: typeof entry.id === "string" ? entry.id : null,
        path: typeof entry.path === "string" ? entry.path : undefined,
      });
    }
  }
  return items;
}

function parseStep(value: unknown): WorkflowStep | undefined {
  if (value === "validate" || value === "issue" || value === "event" || value === "summary") {
    return value;
  }
  return undefined;
}

function parseProvider(value: unknown): ProviderId | null {
  if (value === "calendar" || value === "trello" || value === "dropbox") return value;
  return null;
}

function parseAgentStatus(value: unknown): AgentRunStatus | null {
  if (
    value === "idle" ||
    value === "working" ||
    value === "awaiting_input" ||
    value === "awaiting_approval" ||
    value === "interrupted" ||
    value === "cancelled"
  ) {
    return value;
  }
  return null;
}

function toMappedClientError(error: unknown, httpStatus: number): KickoffApiError {
  const errorObj = isRecord(error) && isRecord(error.error) ? error.error : {};
  return new KickoffApiError(
    mapApiError({
      code: typeof errorObj.code === "string" ? errorObj.code : undefined,
      step: parseStep(errorObj.step),
      retryable: typeof errorObj.retryable === "boolean" ? errorObj.retryable : undefined,
      leftovers: parseLeftovers(errorObj.leftovers),
      httpStatus,
    }),
  );
}

/**
 * Calls the separate Agent service (`/agent/*`), which is hosted independently of the API OpenAPI
 * spec.
 */
async function fetchAgentJson(url: string, init?: RequestInit): Promise<unknown> {
  try {
    const response = await fetch(url, {
      credentials: "include",
      ...init,
    });
    const text = await response.text();
    let parsed: unknown = null;
    if (text) {
      try {
        parsed = JSON.parse(text);
      } catch {
        parsed = null;
      }
    }
    if (!response.ok) {
      throw toMappedClientError(parsed, response.status);
    }
    return parsed;
  } catch (err) {
    if (err instanceof KickoffApiError) throw err;
    throw new KickoffApiError(mapApiError({ code: "network_error" }));
  }
}

function mapExecution(raw: ApiPlanExecution | null | undefined): PublishOutcome | null {
  if (!raw) return null;
  const items: PublishedItemResult[] = raw.items.map((entry) => {
    const provider: ProviderId =
      entry.kind === "issue" ? "trello" : entry.kind === "event" ? "calendar" : "dropbox";
    const externalId = entry.external_id ?? null;
    return {
      id: entry.ref,
      provider,
      title: entry.title,
      externalId,
      url: provider === "trello" && externalId ? `https://trello.com/c/${externalId}` : null,
      status: entry.status,
    };
  });

  return {
    revision: `rev-${raw.revision}`,
    status: raw.status === "failed" ? "partial_failure" : raw.status,
    failedStep: raw.failure?.step,
    failureCode: raw.failure?.code,
    items,
    leftovers: raw.leftovers ?? [],
    summaryMarkdown: raw.summary?.markdown ?? "",
  };
}

function parseUnknownExecution(raw: unknown): PublishOutcome | null {
  if (!isRecord(raw) || typeof raw.revision !== "number") return null;
  const rawStatus = raw.status;
  if (rawStatus !== "running" && rawStatus !== "succeeded" && rawStatus !== "failed") return null;

  const items: PublishedItemResult[] = [];
  if (Array.isArray(raw.items)) {
    for (const entry of raw.items) {
      if (!isRecord(entry)) continue;
      const kind = entry.kind;
      const provider: ProviderId | null =
        kind === "issue"
          ? "trello"
          : kind === "event"
            ? "calendar"
            : kind === "summary"
              ? "dropbox"
              : parseProvider(entry.provider);
      const status = entry.status;
      const id =
        typeof entry.ref === "string" ? entry.ref : typeof entry.id === "string" ? entry.id : null;
      if (
        provider &&
        id &&
        typeof entry.title === "string" &&
        (status === "pending" ||
          status === "created" ||
          status === "failed" ||
          status === "uncertain")
      ) {
        const externalId = typeof entry.external_id === "string" ? entry.external_id : null;
        items.push({
          id,
          provider,
          title: entry.title,
          externalId,
          url:
            typeof entry.url === "string"
              ? entry.url
              : provider === "trello" && externalId
                ? `https://trello.com/c/${externalId}`
                : null,
          status,
        });
      }
    }
  }

  const failure = isRecord(raw.failure) ? raw.failure : null;
  const summaryObj = isRecord(raw.summary) ? raw.summary : null;

  return {
    revision: `rev-${raw.revision}`,
    status: rawStatus === "failed" ? "partial_failure" : rawStatus,
    failedStep: parseStep(failure?.step),
    failureCode: typeof failure?.code === "string" ? failure.code : undefined,
    items,
    leftovers: parseLeftovers(raw.leftovers),
    summaryMarkdown: typeof summaryObj?.markdown === "string" ? summaryObj.markdown : "",
  };
}

function mapPlanView(data: ApiPlanView, fallbackRunId = ""): PlanSnapshot {
  const draft: DraftPlan = {
    runId: fallbackRunId,
    planId: data.plan_id,
    serverRevision: data.revision,
    serverDigest: data.digest,
    serverApproved: data.approved,
    trelloListId: data.plan.trello_list_id ?? null,
    destinations: data.destinations.map((dest) => ({
      provider: dest.provider,
      id: dest.id,
      label: dest.label,
      accountId: dest.account_id,
    })),
    assignmentTitle: data.plan.assignment_title,
    dropboxPath: data.plan.summary_folder ?? "",
    tasks: (data.plan.tasks ?? []).map((task) => ({
      id: task.id,
      title: task.title,
      owner: task.owner,
      dueDate: task.due_date ?? "",
    })),
    events: (data.plan.events ?? []).map((event) => ({
      id: event.id,
      title: event.title,
      start: event.start,
      end: event.end,
    })),
  };

  return {
    draft,
    execution: mapExecution(data.execution),
  };
}

function serializePlanDraft(draft: DraftPlan): components["schemas"]["PlanDraft"] {
  const cleanFolder = normalizeSummaryFolder(draft.dropboxPath);
  return {
    assignment_title: draft.assignmentTitle.trim(),
    tasks: draft.tasks.map((task) => ({
      id: task.id,
      title: task.title.trim(),
      owner: task.owner.trim().slice(0, 80),
      due_date: task.dueDate.trim() ? task.dueDate.trim() : null,
    })),
    events: draft.events.map((event) => ({
      id: event.id,
      title: event.title.trim(),
      start: event.start,
      end: event.end,
    })),
    trello_list_id: draft.trelloListId?.trim() || null,
    summary_folder: cleanFolder || null,
  };
}

function parseInlineDraft(raw: unknown, runId: string): DraftPlan | null {
  if (!isRecord(raw) || typeof raw.assignment_title !== "string") return null;

  const tasks: DraftPlan["tasks"] = [];
  if (Array.isArray(raw.tasks)) {
    for (let idx = 0; idx < raw.tasks.length; idx += 1) {
      const item = raw.tasks[idx];
      if (!isRecord(item) || typeof item.title !== "string") continue;
      tasks.push({
        id: typeof item.id === "string" ? item.id : `t${idx + 1}`,
        title: item.title,
        owner: typeof item.owner === "string" ? item.owner : "",
        dueDate: typeof item.due_date === "string" ? item.due_date : "",
      });
    }
  }

  const events: DraftPlan["events"] = [];
  if (Array.isArray(raw.events)) {
    for (let idx = 0; idx < raw.events.length; idx += 1) {
      const item = raw.events[idx];
      if (
        !isRecord(item) ||
        typeof item.title !== "string" ||
        typeof item.start !== "string" ||
        typeof item.end !== "string"
      ) {
        continue;
      }
      events.push({
        id: typeof item.id === "string" ? item.id : `e${idx + 1}`,
        title: item.title,
        start: item.start,
        end: item.end,
      });
    }
  }

  return {
    runId,
    planId: null,
    serverRevision: null,
    serverDigest: null,
    serverApproved: false,
    trelloListId: typeof raw.trello_list_id === "string" ? raw.trello_list_id : null,
    destinations: [],
    assignmentTitle: raw.assignment_title,
    dropboxPath: typeof raw.summary_folder === "string" ? raw.summary_folder : "/Apps/Kickoff",
    tasks,
    events,
  };
}

function parseAgentProgress(raw: unknown): AgentProgress {
  if (!isRecord(raw) || typeof raw.run_id !== "string") {
    throw new KickoffApiError(mapApiError({ code: "unknown" }));
  }
  const status = parseAgentStatus(raw.status);
  if (!status) {
    throw new KickoffApiError(mapApiError({ code: "unknown" }));
  }
  return {
    runId: raw.run_id,
    turnId: typeof raw.turn_id === "string" ? raw.turn_id : null,
    status,
    draft: parseInlineDraft(raw.draft, raw.run_id),
    planId: typeof raw.plan_id === "string" ? raw.plan_id : null,
    revision: typeof raw.revision === "number" ? raw.revision : null,
    message: typeof raw.message === "string" ? raw.message : null,
  };
}

function mapRemainingItem(item: ApiRemainingItem): WhatsLeftItem {
  return {
    id: item.id,
    provider: item.provider,
    title: item.title,
    dueAt: item.due_at,
    owner: item.owner,
    url: item.url,
    planId: item.plan_id,
    assignmentTitle: item.assignment_title,
  };
}

function isProgressProvider(value: unknown): value is ApiRemainingItem["provider"] {
  return value === "trello" || value === "calendar";
}

function isRemainingItem(value: unknown): value is ApiRemainingItem {
  return (
    isRecord(value) &&
    typeof value.id === "string" &&
    isProgressProvider(value.provider) &&
    typeof value.title === "string" &&
    typeof value.due_at === "string" &&
    (value.owner === null || typeof value.owner === "string") &&
    (value.url === null || typeof value.url === "string") &&
    typeof value.plan_id === "string" &&
    typeof value.assignment_title === "string"
  );
}

/**
 * Calls Quick schedule through the generated OpenAPI client: uses M2
 * `/api/workflows/scheduled-issues` when per-user destinations are supplied, or M1
 * `/workflows/scheduled-issues` otherwise.
 */
export async function runScheduledIssueWorkflow(
  payload: QuickScheduleInput,
): Promise<ScheduledIssueResponse> {
  try {
    if (payload.trello_list_id && payload.summary_folder) {
      const { data, error, response } = await rawClient.POST("/api/workflows/scheduled-issues", {
        body: {
          title: payload.title,
          start: payload.start,
          end: payload.end,
          trello_list_id: payload.trello_list_id,
          summary_folder: payload.summary_folder,
        },
        headers: buildWriteHeaders(),
      });
      if (data) return data;
      throw toMappedClientError(error, response.status);
    }

    const { data, error, response } = await rawClient.POST("/workflows/scheduled-issues", {
      body: {
        title: payload.title,
        start: payload.start,
        end: payload.end,
      },
      headers: buildWriteHeaders(),
    });
    if (data) return data;
    throw toMappedClientError(error, response.status);
  } catch (err) {
    if (err instanceof KickoffApiError) throw err;
    throw new KickoffApiError(mapApiError({ code: "network_error" }));
  }
}

const DISCONNECTED_CONNECTIONS: SessionState["connections"] = [
  { provider: "calendar", status: "disconnected", accountLabel: null, targetLabel: null },
  { provider: "trello", status: "disconnected", accountLabel: null, targetLabel: null },
  { provider: "dropbox", status: "disconnected", accountLabel: null, targetLabel: null },
];

export async function fetchSession(): Promise<SessionState> {
  try {
    const { data, response } = await rawClient.GET("/api/auth/session");
    if (response.status === 401) {
      setCsrfToken(null);
      return {
        authenticated: false,
        user: null,
        csrfToken: null,
        connections: DISCONNECTED_CONNECTIONS,
      };
    }
    if (!response.ok || !data) {
      throw new KickoffApiError(mapApiError({ httpStatus: response.status }));
    }

    setCsrfToken(data.csrf_token);

    return {
      authenticated: true,
      user: {
        id: data.user.id,
        displayName: "Signed in",
        email: "",
      },
      csrfToken: data.csrf_token,
      connections: data.connections.map((item) => ({
        provider: item.provider,
        status: item.status,
        accountLabel: item.account_label,
        targetLabel: item.target_label,
      })),
    };
  } catch (err) {
    if (err instanceof KickoffApiError) throw err;
    throw new KickoffApiError(mapApiError({ code: "network_error" }));
  }
}

export async function logoutSession(allDevices: boolean): Promise<void> {
  try {
    const { response } = allDevices
      ? await rawClient.POST("/api/auth/logout-all", { headers: buildWriteHeaders() })
      : await rawClient.POST("/api/auth/logout", { headers: buildWriteHeaders() });
    if (!response.ok) {
      throw new KickoffApiError(mapApiError({ httpStatus: response.status }));
    }
    setCsrfToken(null);
  } catch (err) {
    if (err instanceof KickoffApiError) throw err;
    throw new KickoffApiError(mapApiError({ code: "network_error" }));
  }
}

export async function disconnectProvider(provider: ProviderId): Promise<DisconnectResult> {
  try {
    const { data, response } = await rawClient.DELETE("/api/connections/{provider}", {
      params: { path: { provider } },
      headers: buildWriteHeaders(),
    });
    if (!response.ok || !data) {
      throw new KickoffApiError(mapApiError({ httpStatus: response.status }));
    }
    return {
      status: data.status,
      providerRevocation: data.provider_revocation,
    };
  } catch (err) {
    if (err instanceof KickoffApiError) throw err;
    throw new KickoffApiError(mapApiError({ code: "network_error" }));
  }
}

export async function createAgentRun(): Promise<string> {
  try {
    const { data, error, response } = await rawClient.POST("/api/runs", {
      headers: buildWriteHeaders(),
    });
    if (data?.run_id) return data.run_id;
    throw toMappedClientError(error, response.status);
  } catch (err) {
    if (err instanceof KickoffApiError) throw err;
    throw new KickoffApiError(mapApiError({ code: "network_error" }));
  }
}

export async function submitAgentTurn(input: {
  runId: string;
  turnId: string;
  handout: string;
  members: string[];
  previousTurnId?: string | null;
  clarification?: string | null;
}): Promise<AgentProgress> {
  const body: Record<string, unknown> = {
    turn_id: input.turnId,
    handout: input.handout,
    members: input.members,
  };
  if (input.previousTurnId) body.previous_turn_id = input.previousTurnId;
  if (input.clarification?.trim()) body.clarification = input.clarification.trim();

  const raw = await fetchAgentJson(`/agent/runs/${encodeURIComponent(input.runId)}/turns`, {
    method: "POST",
    headers: buildWriteHeaders(),
    body: JSON.stringify(body),
  });
  return parseAgentProgress(raw);
}

export async function pollAgentRun(runId: string): Promise<AgentProgress> {
  const raw = await fetchAgentJson(`/agent/runs/${encodeURIComponent(runId)}`);
  return parseAgentProgress(raw);
}

export async function cancelAgentRun(runId: string): Promise<AgentProgress> {
  const raw = await fetchAgentJson(`/agent/runs/${encodeURIComponent(runId)}/cancel`, {
    method: "POST",
    headers: buildWriteHeaders(),
  });
  return parseAgentProgress(raw);
}

export async function listSavedPlans(): Promise<PlanListItem[]> {
  try {
    const { data, error, response } = await rawClient.GET("/api/plans");
    if (!data) throw toMappedClientError(error, response.status);
    return data.plans.map((entry) => ({
      planId: entry.plan_id,
      assignmentTitle: entry.assignment_title,
      revision: entry.revision,
      approved: entry.approved,
      executionStatus: entry.execution_status,
      updatedAt: entry.updated_at,
    }));
  } catch (err) {
    if (err instanceof KickoffApiError) throw err;
    throw new KickoffApiError(mapApiError({ code: "network_error" }));
  }
}

export async function fetchPlan(planId: string, runId = ""): Promise<PlanSnapshot> {
  try {
    const { data, error, response } = await rawClient.GET("/api/plans/{plan_id}", {
      params: { path: { plan_id: planId } },
    });
    if (!data) throw toMappedClientError(error, response.status);
    return mapPlanView(data, runId);
  } catch (err) {
    if (err instanceof KickoffApiError) throw err;
    throw new KickoffApiError(mapApiError({ code: "network_error" }));
  }
}

export async function fetchTrelloLists(): Promise<TrelloListOption[]> {
  try {
    const { data, error, response } = await rawClient.GET("/api/destinations/trello/lists");
    if (!data) throw toMappedClientError(error, response.status);
    return data.lists;
  } catch (err) {
    if (err instanceof KickoffApiError) throw err;
    throw new KickoffApiError(mapApiError({ code: "network_error" }));
  }
}

export async function savePlanRevision(input: {
  planId: string;
  baseRevision: number;
  plan: DraftPlan;
}): Promise<PlanSnapshot> {
  try {
    const { data, error, response } = await rawClient.POST("/api/plans/{plan_id}/revisions", {
      params: { path: { plan_id: input.planId } },
      body: {
        base_revision: input.baseRevision,
        plan: serializePlanDraft(input.plan),
      },
      headers: buildWriteHeaders(),
    });
    if (!data) throw toMappedClientError(error, response.status);
    return mapPlanView(data, input.plan.runId);
  } catch (err) {
    if (err instanceof KickoffApiError) throw err;
    throw new KickoffApiError(mapApiError({ code: "network_error" }));
  }
}

export async function approvePlanRevision(input: {
  planId: string;
  revision: number;
  digest: string;
  runId?: string;
}): Promise<PlanSnapshot> {
  try {
    const { data, error, response } = await rawClient.POST("/api/plans/{plan_id}/approval", {
      params: { path: { plan_id: input.planId } },
      body: {
        revision: input.revision,
        digest: input.digest,
      },
      headers: buildWriteHeaders(),
    });
    if (!data) throw toMappedClientError(error, response.status);
    return mapPlanView(data, input.runId ?? "");
  } catch (err) {
    if (err instanceof KickoffApiError) throw err;
    throw new KickoffApiError(mapApiError({ code: "network_error" }));
  }
}

/** Triggers the Agent's approved-plan publish handoff and returns the recorded execution state. */
export async function triggerAgentPublish(input: {
  runId: string;
  planId: string;
  revision: number;
}): Promise<PublishOutcome> {
  const raw = await fetchAgentJson(
    `/agent/runs/${encodeURIComponent(input.runId)}/plans/${encodeURIComponent(input.planId)}/publish`,
    {
      method: "POST",
      headers: buildWriteHeaders(),
      body: JSON.stringify({ revision: input.revision }),
    },
  );
  const parsed = parseUnknownExecution(raw);
  if (!parsed) {
    throw new KickoffApiError(mapApiError({ code: "unknown" }));
  }
  return parsed;
}

export async function queryWhatsLeft(input: {
  cutoffDate: string;
  question: string;
  timezone?: string;
}): Promise<WhatsLeftResponse> {
  try {
    const { data, error, response } = await rawClient.GET("/api/progress/whats-left", {
      params: {
        query: {
          cutoff_date: input.cutoffDate,
          question: input.question,
          timezone: input.timezone ?? getBrowserTimeZone(),
        },
      },
    });
    if (!data) throw toMappedClientError(error, response.status);
    return {
      cutoffDate: data.cutoff_date,
      question: data.question,
      summary: data.summary,
      items: data.items.map(mapRemainingItem),
      unconfirmed: data.unconfirmed.map(mapRemainingItem),
      missingProviders: data.missing_providers,
      unavailableProviders: data.unavailable_providers,
    };
  } catch (err) {
    if (err instanceof KickoffApiError) throw err;
    throw new KickoffApiError(mapApiError({ code: "network_error" }));
  }
}

export async function askAgentProgress(input: {
  runId: string;
  message: string;
  timezone: string;
}): Promise<ProgressChatResponse> {
  const raw = await fetchAgentJson(`/agent/runs/${encodeURIComponent(input.runId)}/chat`, {
    method: "POST",
    headers: buildWriteHeaders(),
    body: JSON.stringify({ message: input.message, timezone: input.timezone }),
  });
  if (isRecord(raw) && typeof raw.message === "string") {
    if (raw.status === "awaiting_input") {
      return { status: "awaiting_input", message: raw.message };
    }
    if (
      raw.status === "answered" &&
      typeof raw.cutoff_date === "string" &&
      Array.isArray(raw.items) &&
      raw.items.every(isRemainingItem) &&
      Array.isArray(raw.unconfirmed) &&
      raw.unconfirmed.every(isRemainingItem) &&
      Array.isArray(raw.missing_providers) &&
      raw.missing_providers.every(isProgressProvider) &&
      Array.isArray(raw.unavailable_providers) &&
      raw.unavailable_providers.every(isProgressProvider)
    ) {
      return {
        status: "answered",
        result: {
          question: input.message,
          cutoffDate: raw.cutoff_date,
          summary: raw.message,
          items: raw.items.map(mapRemainingItem),
          unconfirmed: raw.unconfirmed.map(mapRemainingItem),
          missingProviders: raw.missing_providers,
          unavailableProviders: raw.unavailable_providers,
        },
      };
    }
  }
  throw new KickoffApiError(mapApiError({ code: "unknown" }));
}
