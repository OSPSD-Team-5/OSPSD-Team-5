import createClient from "openapi-fetch";

import type { paths } from "@/api/generated";
import type {
  DisconnectResult,
  DraftPlan,
  ProviderId,
  PublishOutcome,
  ScheduledIssueRequest,
  ScheduledIssueResponse,
  SessionState,
  WhatsLeftResponse,
} from "@/api/types";
import { mapApiError, type Leftover, type MappedUiError, type WorkflowStep } from "@/lib/errors";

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

/** Calls the live Level 2 composed workflow endpoint using the generated OpenAPI client. */
export async function runScheduledIssueWorkflow(
  payload: ScheduledIssueRequest,
): Promise<ScheduledIssueResponse> {
  try {
    const { data, error, response } = await rawClient.POST("/workflows/scheduled-issues", {
      body: payload,
      headers: buildWriteHeaders(),
    });
    if (data) return data;

    const workflowError = error as
      | {
          error?: {
            code?: string;
            step?: WorkflowStep;
            retryable?: boolean;
            leftovers?: Leftover[];
          };
        }
      | undefined;

    throw new KickoffApiError(
      mapApiError({
        code: workflowError?.error?.code,
        step: workflowError?.error?.step,
        retryable: workflowError?.error?.retryable,
        leftovers: workflowError?.error?.leftovers,
        httpStatus: response.status,
      }),
    );
  } catch (err) {
    if (err instanceof KickoffApiError) throw err;
    throw new KickoffApiError(mapApiError({ code: "network_error" }));
  }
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

async function fetchJson(url: string, init?: RequestInit): Promise<unknown> {
  try {
    const response = await fetch(url, {
      credentials: "include",
      ...init,
    });
    const text = await response.text();
    const parsed: unknown = text ? JSON.parse(text) : null;
    if (!response.ok) {
      const errorObj = isRecord(parsed) && isRecord(parsed.error) ? parsed.error : {};
      const code = typeof errorObj.code === "string" ? errorObj.code : undefined;
      const step = parseStep(errorObj.step);
      const retryable = typeof errorObj.retryable === "boolean" ? errorObj.retryable : undefined;
      const leftovers = parseLeftovers(errorObj.leftovers);
      throw new KickoffApiError(
        mapApiError({
          code,
          step,
          retryable,
          leftovers,
          httpStatus: response.status,
        }),
      );
    }
    return parsed;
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

export async function draftPlanFromHandout(input: {
  handout: string;
  members: string[];
}): Promise<DraftPlan> {
  const raw = await fetchJson("/api/plans/draft", {
    method: "POST",
    headers: buildWriteHeaders(),
    body: JSON.stringify(input),
  });
  if (
    !isRecord(raw) ||
    typeof raw.runId !== "string" ||
    typeof raw.assignmentTitle !== "string" ||
    typeof raw.dropboxPath !== "string"
  ) {
    throw new KickoffApiError(mapApiError({ code: "unknown" }));
  }

  const tasks: DraftPlan["tasks"] = [];
  if (Array.isArray(raw.tasks)) {
    for (const item of raw.tasks) {
      if (
        isRecord(item) &&
        typeof item.id === "string" &&
        typeof item.title === "string" &&
        typeof item.owner === "string" &&
        typeof item.dueDate === "string"
      ) {
        tasks.push({ id: item.id, title: item.title, owner: item.owner, dueDate: item.dueDate });
      }
    }
  }

  const events: DraftPlan["events"] = [];
  if (Array.isArray(raw.events)) {
    for (const item of raw.events) {
      if (
        isRecord(item) &&
        typeof item.id === "string" &&
        typeof item.title === "string" &&
        typeof item.start === "string" &&
        typeof item.end === "string"
      ) {
        events.push({ id: item.id, title: item.title, start: item.start, end: item.end });
      }
    }
  }

  return {
    runId: raw.runId,
    assignmentTitle: raw.assignmentTitle,
    dropboxPath: raw.dropboxPath,
    tasks,
    events,
  };
}

export async function approveAndPublishPlan(input: {
  plan: DraftPlan;
  revision: string;
}): Promise<PublishOutcome> {
  const raw = await fetchJson("/api/plans/publish", {
    method: "POST",
    headers: buildWriteHeaders(),
    body: JSON.stringify(input),
  });
  if (
    !isRecord(raw) ||
    typeof raw.revision !== "string" ||
    (raw.status !== "succeeded" && raw.status !== "partial_failure")
  ) {
    throw new KickoffApiError(mapApiError({ code: "unknown" }));
  }

  const items: PublishOutcome["items"] = [];
  if (Array.isArray(raw.items)) {
    for (const entry of raw.items) {
      if (!isRecord(entry)) continue;
      const provider = parseProvider(entry.provider);
      const status = entry.status;
      if (
        provider &&
        typeof entry.id === "string" &&
        typeof entry.title === "string" &&
        (status === "created" || status === "failed" || status === "uncertain")
      ) {
        items.push({
          id: entry.id,
          provider,
          title: entry.title,
          externalId: typeof entry.externalId === "string" ? entry.externalId : null,
          url: typeof entry.url === "string" ? entry.url : null,
          status,
        });
      }
    }
  }

  return {
    revision: raw.revision,
    status: raw.status,
    failedStep: parseStep(raw.failedStep),
    items,
    leftovers: parseLeftovers(raw.leftovers),
    summaryMarkdown: typeof raw.summaryMarkdown === "string" ? raw.summaryMarkdown : "",
  };
}

export async function queryWhatsLeft(input: {
  cutoffDate: string;
  question: string;
}): Promise<WhatsLeftResponse> {
  const params = new URLSearchParams({
    cutoff_date: input.cutoffDate,
    question: input.question,
  });
  const raw = await fetchJson(`/api/progress/whats-left?${params.toString()}`);
  if (
    !isRecord(raw) ||
    typeof raw.summary !== "string" ||
    typeof raw.cutoffDate !== "string" ||
    typeof raw.question !== "string"
  ) {
    throw new KickoffApiError(mapApiError({ code: "unknown" }));
  }

  const items: WhatsLeftResponse["items"] = [];
  if (Array.isArray(raw.items)) {
    for (const entry of raw.items) {
      if (
        isRecord(entry) &&
        typeof entry.id === "string" &&
        (entry.provider === "trello" || entry.provider === "calendar") &&
        typeof entry.title === "string" &&
        typeof entry.dueAt === "string"
      ) {
        items.push({
          id: entry.id,
          provider: entry.provider,
          title: entry.title,
          dueAt: entry.dueAt,
          owner: typeof entry.owner === "string" ? entry.owner : null,
          url: typeof entry.url === "string" ? entry.url : null,
        });
      }
    }
  }

  const missingProviders: ("trello" | "calendar")[] = [];
  if (Array.isArray(raw.missingProviders)) {
    for (const entry of raw.missingProviders) {
      if (entry === "trello" || entry === "calendar") missingProviders.push(entry);
    }
  }

  return {
    cutoffDate: raw.cutoffDate,
    question: raw.question,
    summary: raw.summary,
    items,
    missingProviders,
  };
}
