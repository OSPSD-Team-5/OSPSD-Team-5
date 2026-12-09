import type { components } from "@/api/generated";

export type ApiErrorCode =
  | components["schemas"]["ErrorCode"]
  | "reconnect_required"
  | "approval_required"
  | "destination_required"
  | "destination_unavailable"
  | "provider_uncertain"
  | "session_ended"
  | "execution_paused"
  | "conflict"
  | "rate_limited"
  | "unauthorized"
  | "network_error"
  | "unknown";

export type WorkflowStep = components["schemas"]["WorkflowErrorDetails"]["step"];
export type Leftover = components["schemas"]["Leftover"];

export interface MappedUiError {
  code: ApiErrorCode;
  step?: WorkflowStep;
  title: string;
  guidance: string;
  retryable: boolean;
  leftovers: Leftover[];
  reconnectProvider?: "calendar" | "trello" | "dropbox";
}

const STEP_LABELS: Record<WorkflowStep, string> = {
  validate: "Input check",
  issue: "Trello task",
  event: "Google Calendar event",
  summary: "Dropbox summary",
};

const STEP_TO_PROVIDER: Partial<Record<WorkflowStep, "trello" | "calendar" | "dropbox">> = {
  issue: "trello",
  event: "calendar",
  summary: "dropbox",
};

const ERROR_COPY: Record<ApiErrorCode, { title: string; guidance: string }> = {
  invalid_input: {
    title: "Check the form fields",
    guidance: "Verify required fields, date ranges, and folder paths, then try again.",
  },
  not_found: {
    title: "Record not found",
    guidance:
      "The referenced item no longer exists in the connected service. Refresh and try again.",
  },
  access_denied: {
    title: "Provider permission denied",
    guidance: "Reconnect the affected service in Connections to grant access, then try again.",
  },
  reconnect_required: {
    title: "Connection needs attention",
    guidance:
      "Reconnect the affected service before publishing. Your edited draft is still saved here.",
  },
  approval_required: {
    title: "Approval needed",
    guidance: "Review the latest revision and confirm approval before publishing.",
  },
  destination_required: {
    title: "Destination required",
    guidance: "Select a Trello list and Dropbox folder, then save the plan before approving.",
  },
  destination_unavailable: {
    title: "Destination changed or unavailable",
    guidance:
      "Check your selected Trello list and connected account in Connections, save a fresh revision, and approve again.",
  },
  provider_uncertain: {
    title: "Write status uncertain",
    guidance:
      "Do not resend automatically. Check the items listed below in your connected apps before retrying.",
  },
  session_ended: {
    title: "Session ended during publish",
    guidance: "Sign in again on Connections and inspect any items already created before retrying.",
  },
  conflict: {
    title: "Plan changed on the server",
    guidance: "Reload the latest revision to review changes before saving or approving.",
  },
  rate_limited: {
    title: "Too many requests",
    guidance: "Wait a few seconds before trying again.",
  },
  provider_error: {
    title: "External service failed",
    guidance: "Review any items listed below before retrying so you do not create duplicates.",
  },
  provider_unavailable: {
    title: "Service temporarily unavailable",
    guidance: "Check that the provider is configured and connected, then retry once it recovers.",
  },
  execution_paused: {
    title: "Drafting and publishing are paused",
    guidance: "You can still open saved plans and check progress. Try again once work resumes.",
  },
  unauthorized: {
    title: "Sign in required",
    guidance: "Sign in with Google on Connected apps to continue.",
  },
  network_error: {
    title: "Could not reach the Kickoff API",
    guidance: "Confirm the API service is running and check your network connection, then retry.",
  },
  unknown: {
    title: "Something went wrong",
    guidance: "Retry the action. If it fails again, check Connections and service status.",
  },
};

export function stepLabel(step: WorkflowStep): string {
  return STEP_LABELS[step];
}

/**
 * Translates a typed API or workflow error into safe, user-facing guidance. Never surfaces raw
 * server or library error text.
 */
export function mapApiError(input: {
  code?: string;
  step?: WorkflowStep;
  retryable?: boolean;
  leftovers?: Leftover[];
  httpStatus?: number;
}): MappedUiError {
  const code = normalizeErrorCode(input.code, input.httpStatus);
  const copy = ERROR_COPY[code];
  const leftovers = input.leftovers ?? [];
  const stepText = input.step ? ` (${STEP_LABELS[input.step]})` : "";
  const reconnectProvider =
    code === "reconnect_required" || code === "access_denied" || code === "destination_unavailable"
      ? input.step
        ? STEP_TO_PROVIDER[input.step]
        : undefined
      : undefined;

  let guidance = copy.guidance;
  if (leftovers.length > 0) {
    guidance =
      "Do not resend automatically. Check the items listed below in each service and remove or keep them before starting a new request.";
  } else if (input.retryable) {
    guidance = `${copy.guidance} No changes were left behind, so retrying is safe.`;
  }

  return {
    code,
    step: input.step,
    title: `${copy.title}${stepText}`,
    guidance,
    retryable: Boolean(input.retryable) && leftovers.length === 0,
    leftovers,
    reconnectProvider,
  };
}

function isApiErrorCode(code: string): code is ApiErrorCode {
  return (
    code === "invalid_input" ||
    code === "not_found" ||
    code === "access_denied" ||
    code === "provider_error" ||
    code === "provider_unavailable" ||
    code === "reconnect_required" ||
    code === "approval_required" ||
    code === "destination_required" ||
    code === "destination_unavailable" ||
    code === "provider_uncertain" ||
    code === "session_ended" ||
    code === "execution_paused" ||
    code === "conflict" ||
    code === "rate_limited" ||
    code === "unauthorized" ||
    code === "network_error" ||
    code === "unknown"
  );
}

function normalizeErrorCode(
  code: string | undefined,
  httpStatus: number | undefined,
): ApiErrorCode {
  if (httpStatus === 401) return "unauthorized";
  if (code && isApiErrorCode(code)) return code;
  if (httpStatus === 400 || httpStatus === 422) return "invalid_input";
  if (httpStatus === 403) return "access_denied";
  if (httpStatus === 404) return "not_found";
  if (httpStatus === 409) return "conflict";
  if (httpStatus === 429) return "rate_limited";
  if (httpStatus === 503) return "provider_unavailable";
  if (httpStatus && httpStatus >= 500) return "provider_error";
  return "unknown";
}
