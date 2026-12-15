import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import {
  AlertTriangle,
  ArrowUpRight,
  Calendar,
  Check,
  CheckCircle2,
  Clock,
  Copy,
  FileCode2,
  FileText,
  FolderOpen,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  RotateCcw,
  Save,
  Send,
  Sparkles,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import {
  useEffect,
  useRef,
  useState,
  type ChangeEvent,
  type FormEvent,
  type ReactNode,
} from "react";
import { toast } from "sonner";

import {
  approvePlanRevision,
  cancelAgentRun,
  createAgentRun,
  fetchPlan,
  fetchTrelloLists,
  KickoffApiError,
  listSavedPlans,
  pollAgentRun,
  savePlanRevision,
  submitAgentTurn,
  triggerAgentPublish,
} from "@/api/client";
import {
  buildPreviewDraft,
  buildPreviewPublishOutcome,
  SAMPLE_HANDOUT,
  SAMPLE_MEMBERS,
} from "@/api/preview-data";
import type {
  AgentProgress,
  DraftPlan,
  PlannedEvent,
  PlannedTask,
  PublishOutcome,
} from "@/api/types";
import { useAppContext } from "@/components/app-context";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/dialog";
import {
  InlineDateInput,
  InlineSelect,
  InlineTextInput,
  InlineWrapInput,
} from "@/components/ui/inline-edit";
import { mapApiError, type MappedUiError } from "@/lib/errors";
import { computePlanRevision } from "@/lib/plan-revision";
import {
  addCalendarDays,
  getBrowserTimeZone,
  tomorrowLocal,
  todayCalendarDay,
  avatarToneClass,
  cn,
  localTimeToIso,
  formatDuration,
  getInitials,
  safeExternalUrl,
  localTimeParts,
} from "@/lib/utils";

const DATE_PATTERN =
  /(\b(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)(?:day|nesday|sday|urday)?,?\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2}(?:,\s*\d{4})?\b|\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2}(?:,\s*\d{4})?\b|\b\d{4}-\d{2}-\d{2}\b)/gi;

function parseMemberList(raw: string): string[] {
  return raw
    .split(",")
    .map((entry) => entry.trim())
    .filter(Boolean);
}

function renderSummaryPreview(plan: DraftPlan, revision: string): string {
  return [
    `# ${plan.assignmentTitle}`,
    "",
    `Revision: \`${revision}\``,
    "",
    "## Trello cards",
    ...plan.tasks.map(
      (task) =>
        `- [ ] ${task.title} (${task.owner || "Unassigned"} • due ${task.dueDate || "TBD"})`,
    ),
    "",
    "## Calendar milestones",
    ...plan.events.map((event) => `- ${event.title} (${event.start} -> ${event.end})`),
  ].join("\n");
}

function renderHighlightedLine(line: string, lineIndex: number): ReactNode {
  const trimmed = line.trim();
  const isNumberedDeliverable = /^\d+\.\s+/.test(trimmed);
  const parts = line.split(DATE_PATTERN);

  return (
    <span
      key={lineIndex}
      className={cn(
        "block leading-relaxed",
        lineIndex === 0 ? "text-foreground font-semibold" : "text-foreground/80",
      )}
    >
      {parts.map((part, idx) => {
        if (!part) return null;
        const segmentKey = `line-${lineIndex}-seg-${idx}-${part.slice(0, 12)}`;
        if (idx % 2 === 1) {
          return (
            <mark
              key={segmentKey}
              className="bg-calendar-surface text-calendar border-calendar/35 rounded-[3px] border-b px-1 py-0.25 font-medium"
            >
              {part}
            </mark>
          );
        }
        if (isNumberedDeliverable && idx === 0) {
          const match = /^(\d+\.\s+)(.*)$/.exec(part);
          if (match) {
            return (
              <span key={segmentKey}>
                <span className="text-muted-foreground font-mono text-[11px]">{match[1]}</span>
                <mark className="bg-trello-surface text-foreground border-trello/30 rounded-[3px] border-b px-0.5">
                  {match[2]}
                </mark>
              </span>
            );
          }
        }
        return <span key={segmentKey}>{part}</span>;
      })}
      {trimmed.length === 0 ? "\u00A0" : null}
    </span>
  );
}

interface SprintDayColumn {
  isoDate: string;
  weekday: string;
  dayNum: string;
  isDueDay: boolean;
  tasks: PlannedTask[];
  events: PlannedEvent[];
}

function buildSprintColumns(plan: DraftPlan): SprintDayColumn[] {
  const allDates: number[] = [];
  for (const task of plan.tasks) {
    if (!task.dueDate) continue;
    const ms = Date.parse(`${task.dueDate}T12:00:00Z`);
    if (!Number.isNaN(ms)) allDates.push(ms);
  }
  for (const event of plan.events) {
    const { date } = localTimeParts(event.start);
    const ms = Date.parse(`${date}T12:00:00Z`);
    if (!Number.isNaN(ms)) allDates.push(ms);
  }

  const dayMs = 86_400_000;
  const endMs =
    allDates.length > 0
      ? Math.max(...allDates)
      : Date.parse(todayCalendarDay(getBrowserTimeZone()) + "T12:00:00Z");
  const startMs = endMs - 4 * dayMs;

  const weekdayFmt = new Intl.DateTimeFormat("en-US", { weekday: "short", timeZone: "UTC" });
  const columns: SprintDayColumn[] = [];

  for (let i = 0; i < 5; i += 1) {
    const current = new Date(startMs + i * dayMs);
    const yyyy = String(current.getUTCFullYear()).padStart(4, "0");
    const mm = String(current.getUTCMonth() + 1).padStart(2, "0");
    const dd = String(current.getUTCDate()).padStart(2, "0");
    const isoDate = `${yyyy}-${mm}-${dd}`;
    columns.push({
      isoDate,
      weekday: weekdayFmt.format(current),
      dayNum: String(current.getUTCDate()),
      isDueDay: plan.tasks.some((task) => task.dueDate === isoDate),
      tasks: plan.tasks.filter((task) => task.dueDate === isoDate),
      events: plan.events.filter((event) => localTimeParts(event.start).date === isoDate),
    });
  }

  return columns;
}

function formatCompactTime(iso: string): string {
  const { time } = localTimeParts(iso);
  const [hhRaw, mmRaw] = time.split(":");
  const hh = Number(hhRaw ?? 0);
  const mm = mmRaw ?? "00";
  const period = hh >= 12 ? "p" : "a";
  const hour12 = hh % 12 === 0 ? 12 : hh % 12;
  return mm === "00" ? `${hour12}${period}` : `${hour12}:${mm}${period}`;
}

function providerDotClass(provider: "trello" | "calendar" | "dropbox"): string {
  if (provider === "trello") return "bg-trello";
  if (provider === "calendar") return "bg-calendar";
  return "bg-dropbox";
}

function providerName(provider: "trello" | "calendar" | "dropbox"): string {
  if (provider === "trello") return "Trello";
  if (provider === "calendar") return "Google Calendar";
  return "Dropbox";
}

function createTurnUuid(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  const bytes = new Uint8Array(16);
  if (typeof crypto !== "undefined" && typeof crypto.getRandomValues === "function") {
    crypto.getRandomValues(bytes);
  }
  bytes[6] = ((bytes[6] ?? 0) & 0x0f) | 0x40;
  bytes[8] = ((bytes[8] ?? 0) & 0x3f) | 0x80;
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

function isAmbiguousPublishError(err: unknown): boolean {
  if (!(err instanceof KickoffApiError)) return true;
  const code = err.uiError.code;
  return (
    code === "network_error" ||
    code === "provider_error" ||
    code === "provider_unavailable" ||
    code === "provider_uncertain" ||
    code === "unknown"
  );
}

function sleepMs(ms: number): Promise<void> {
  return new Promise((resolve) => {
    setTimeout(resolve, ms);
  });
}

export function PlanScreen() {
  const queryClient = useQueryClient();
  const { previewMode, setPreviewMode, session, sessionLoading } = useAppContext();

  const [handout, setHandout] = useState("");
  const [sourceFilename, setSourceFilename] = useState<string | null>(null);
  const [membersInput, setMembersInput] = useState(SAMPLE_MEMBERS);
  const [draft, setDraft] = useState<DraftPlan | null>(null);
  const [approvedRevision, setApprovedRevision] = useState<string | null>(null);
  const [hasUnsavedChanges, setHasUnsavedChanges] = useState(false);
  const invalidMilestone = draft?.events.some((item) => !formatDuration(item.start, item.end));
  const [invalidatedByEdit, setInvalidatedByEdit] = useState(false);
  const [drafting, setDrafting] = useState(false);
  const [savingRevision, setSavingRevision] = useState(false);
  const [approving, setApproving] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [error, setError] = useState<MappedUiError | null>(null);
  const [outcome, setOutcome] = useState<PublishOutcome | null>(null);
  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const [agentProgress, setAgentProgress] = useState<AgentProgress | null>(null);
  const [clarificationInput, setClarificationInput] = useState("");
  const [showHandoutPane, setShowHandoutPane] = useState(
    () => typeof window === "undefined" || window.innerWidth >= 1280,
  );
  const [editingHandout, setEditingHandout] = useState(false);
  const [showMarkdownPreview, setShowMarkdownPreview] = useState(false);
  const [confirmExampleOpen, setConfirmExampleOpen] = useState(false);
  const viewEpochRef = useRef(0);
  const activePlanIdRef = useRef<string | null>(null);
  const editVersionRef = useRef(0);
  const itemIdSeqRef = useRef(1);
  const authModeKey = `${previewMode ? "demo" : "live"}:${session.authenticated ? (session.user?.id ?? "auth") : "anon"}`;
  const prevAuthModeKeyRef = useRef(authModeKey);

  useEffect(() => {
    if (prevAuthModeKeyRef.current !== authModeKey) {
      prevAuthModeKeyRef.current = authModeKey;
      viewEpochRef.current += 1;
      activePlanIdRef.current = null;
      editVersionRef.current += 1;
      setDraft(null);
      setOutcome(null);
      setApprovedRevision(null);
      setHasUnsavedChanges(false);
      setInvalidatedByEdit(false);
      setDrafting(false);
      setPublishing(false);
      setApproving(false);
      setSavingRevision(false);
      setActiveRunId(null);
      setAgentProgress(null);
      setClarificationInput("");
      setError(null);
      setEditingHandout(false);
    }
  }, [authModeKey]);

  useEffect(
    () => () => {
      viewEpochRef.current += 1;
      activePlanIdRef.current = null;
    },
    [],
  );

  function isCurrentView(epoch: number): boolean {
    return epoch === viewEpochRef.current;
  }

  function isCurrentPlanView(epoch: number, planId: string): boolean {
    return epoch === viewEpochRef.current && activePlanIdRef.current === planId;
  }

  const memberOptions = parseMemberList(membersInput);
  const isServerPlan = Boolean(
    !previewMode && draft?.planId && draft.serverRevision != null && draft.serverDigest,
  );
  const currentRevision = draft
    ? isServerPlan
      ? `rev-${draft.serverRevision}${hasUnsavedChanges ? " (edited)" : ""}`
      : computePlanRevision(draft)
    : null;
  const isApproved = isServerPlan
    ? Boolean(draft?.serverApproved && !hasUnsavedChanges)
    : Boolean(currentRevision && approvedRevision === currentRevision);

  const trelloConn = session.connections.find((c) => c.provider === "trello");
  const calendarConn = session.connections.find((c) => c.provider === "calendar");
  const dropboxConn = session.connections.find((c) => c.provider === "dropbox");
  const missingConnections = session.connections.filter((c) => c.status !== "connected");
  const signedOutLive = !previewMode && !sessionLoading && !session.authenticated;
  const hasCustomComposerInput =
    (handout.trim().length > 0 && handout !== SAMPLE_HANDOUT) ||
    (membersInput.trim().length > 0 && membersInput !== SAMPLE_MEMBERS);

  const savedPlansQuery = useQuery({
    queryKey: ["kickoff", "plans"],
    queryFn: listSavedPlans,
    enabled: !previewMode && session.authenticated,
    retry: false,
  });

  const trelloListsQuery = useQuery({
    queryKey: ["kickoff", "trello-lists"],
    queryFn: fetchTrelloLists,
    enabled: !previewMode && session.authenticated && trelloConn?.status === "connected",
    retry: false,
  });

  const trelloDestinationLabel =
    draft?.destinations?.find((dest) => dest.provider === "trello")?.label ??
    trelloListsQuery.data?.find((item) => item.id === draft?.trelloListId)?.label ??
    trelloConn?.targetLabel ??
    "Selected Trello list";
  const calendarTarget =
    draft?.destinations?.find((dest) => dest.provider === "calendar")?.label ??
    calendarConn?.targetLabel ??
    "Primary calendar";
  const dropboxTarget = draft?.dropboxPath.trim() || dropboxConn?.targetLabel || "/Apps/Kickoff";

  function handleFileUpload(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    if (file.size > 200_000) {
      toast.error("Please choose a text or Markdown file under 200 KB.");
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === "string") {
        setHandout(reader.result);
        setSourceFilename(file.name);
        toast.success(`Loaded ${file.name}`);
      }
    };
    reader.readAsText(file);
  }

  function mutateDraft(updater: (current: DraftPlan) => DraftPlan) {
    editVersionRef.current += 1;
    setDraft((current) => {
      if (!current) return current;
      const next = updater(current);
      if (current.planId) {
        if (current.serverApproved) {
          setInvalidatedByEdit(true);
        }
        setHasUnsavedChanges(true);
        return { ...next, serverApproved: false };
      }
      if (approvedRevision && computePlanRevision(next) !== approvedRevision) {
        setApprovedRevision(null);
        setInvalidatedByEdit(true);
      }
      return next;
    });
  }

  async function applyAgentProgress(progress: AgentProgress, epoch: number) {
    if (!isCurrentView(epoch)) return;
    setAgentProgress(progress);
    if (progress.status === "awaiting_approval") {
      if (progress.planId) {
        const snapshot = await fetchPlan(progress.planId, progress.runId);
        if (!isCurrentView(epoch)) return;
        activePlanIdRef.current = snapshot.draft.planId ?? null;
        setDraft(snapshot.draft);
        setOutcome(snapshot.execution);
        setHasUnsavedChanges(false);
        setInvalidatedByEdit(false);
        setEditingHandout(false);
        setShowHandoutPane(typeof window === "undefined" || window.innerWidth >= 1280);
        void queryClient.invalidateQueries({ queryKey: ["kickoff", "plans"] });
        return;
      }
      if (progress.draft) {
        activePlanIdRef.current = null;
        setDraft(progress.draft);
        setOutcome(null);
        setHasUnsavedChanges(false);
        setInvalidatedByEdit(false);
        setEditingHandout(false);
        setShowHandoutPane(typeof window === "undefined" || window.innerWidth >= 1280);
        return;
      }
    }
    if (progress.status === "interrupted") {
      setError({
        code: "provider_unavailable",
        title: "Drafting was interrupted",
        guidance: "The agent run stopped before finishing. Try drafting again.",
        retryable: true,
        leftovers: [],
      });
    } else if (progress.status === "cancelled") {
      toast.info("Drafting cancelled.");
    }
  }

  async function pollAgentUntilSettled(
    runId: string,
    current: AgentProgress,
    remaining: number,
    epoch: number,
  ): Promise<AgentProgress | null> {
    if (!isCurrentView(epoch)) return null;
    if (current.status !== "working" || remaining <= 0) {
      return current;
    }
    await sleepMs(1200);
    if (!isCurrentView(epoch)) return null;
    const next = await pollAgentRun(runId);
    if (!isCurrentView(epoch)) return null;
    setAgentProgress(next);
    return pollAgentUntilSettled(runId, next, remaining - 1, epoch);
  }

  async function pollPublishUntilSettled(
    planId: string,
    runId: string,
    current: PublishOutcome,
    remaining: number,
    epoch: number,
    consecutiveErrors = 0,
  ): Promise<PublishOutcome | null> {
    if (!isCurrentPlanView(epoch, planId)) return null;
    if (current.status !== "running" || remaining <= 0) return current;
    await sleepMs(1200);
    if (!isCurrentPlanView(epoch, planId)) return null;
    try {
      const polled = await fetchPlan(planId, runId);
      if (!isCurrentPlanView(epoch, planId)) return null;
      const next = polled.execution ?? current;
      setOutcome(next);
      return pollPublishUntilSettled(planId, runId, next, remaining - 1, epoch, 0);
    } catch (pollErr) {
      if (!isCurrentPlanView(epoch, planId)) return null;
      if (isAmbiguousPublishError(pollErr) && consecutiveErrors < 2) {
        return pollPublishUntilSettled(
          planId,
          runId,
          current,
          remaining - 1,
          epoch,
          consecutiveErrors + 1,
        );
      }
      throw pollErr;
    }
  }

  async function handleDraft(clarification?: string) {
    if (!handout.trim()) {
      toast.error("Paste an assignment handout or try an example first.");
      return;
    }
    if (signedOutLive) {
      setError(mapApiError({ code: "unauthorized", httpStatus: 401 }));
      return;
    }
    const epoch = viewEpochRef.current + 1;
    viewEpochRef.current = epoch;
    activePlanIdRef.current = null;
    setError(null);
    setOutcome(null);
    setApprovedRevision(null);
    setInvalidatedByEdit(false);
    setHasUnsavedChanges(false);
    setDrafting(true);

    try {
      if (previewMode) {
        const nextPlan = buildPreviewDraft(handout, memberOptions);
        setDraft(nextPlan);
        setEditingHandout(false);
        setShowHandoutPane(typeof window === "undefined" || window.innerWidth >= 1280);
        return;
      }

      const runId = clarification && activeRunId ? activeRunId : await createAgentRun();
      if (!isCurrentView(epoch)) return;
      setActiveRunId(runId);

      const previousTurnId =
        clarification && agentProgress?.runId === runId ? agentProgress.turnId : null;
      const turnId = createTurnUuid();
      let initial: AgentProgress;
      try {
        initial = await submitAgentTurn({
          runId,
          turnId,
          previousTurnId,
          handout,
          members: memberOptions,
          clarification: clarification ?? null,
        });
      } catch (turnErr) {
        if (!isCurrentView(epoch)) return;
        if (!isAmbiguousPublishError(turnErr)) throw turnErr;
        let recovered: AgentProgress;
        try {
          recovered = await pollAgentRun(runId);
        } catch {
          throw turnErr;
        }
        if (recovered.turnId !== turnId) throw turnErr;
        initial = recovered;
      }
      if (!isCurrentView(epoch)) return;
      setAgentProgress(initial);

      const progress = await pollAgentUntilSettled(runId, initial, 45, epoch);
      if (!progress || !isCurrentView(epoch)) return;
      if (progress.status === "working") {
        setError({
          code: "provider_unavailable",
          title: "Still drafting on the server",
          guidance: "The draft is still running. Wait a moment or try drafting again.",
          retryable: true,
          leftovers: [],
        });
        return;
      }
      if (clarification) setClarificationInput("");
      await applyAgentProgress(progress, epoch);
    } catch (err) {
      if (!isCurrentView(epoch)) return;
      if (err instanceof KickoffApiError) {
        setError(err.uiError);
      } else {
        setError(mapApiError({ code: "unknown" }));
      }
    } finally {
      if (isCurrentView(epoch)) setDrafting(false);
    }
  }

  async function handleCancelDraft() {
    if (!activeRunId) return;
    const runIdToCancel = activeRunId;
    const epoch = viewEpochRef.current + 1;
    viewEpochRef.current = epoch;
    setActiveRunId(null);
    try {
      const progress = await cancelAgentRun(runIdToCancel);
      if (!isCurrentView(epoch)) return;
      setAgentProgress(progress);
      toast.info("Cancelled drafting run.");
    } catch (err) {
      if (!isCurrentView(epoch)) return;
      if (err instanceof KickoffApiError) setError(err.uiError);
    } finally {
      if (isCurrentView(epoch)) setDrafting(false);
    }
  }

  async function handleOpenSavedPlan(planId: string) {
    const epoch = viewEpochRef.current + 1;
    viewEpochRef.current = epoch;
    activePlanIdRef.current = planId;
    editVersionRef.current += 1;
    setDrafting(false);
    setPublishing(false);
    setApproving(false);
    setSavingRevision(false);
    setActiveRunId(null);
    setAgentProgress(null);
    setError(null);
    try {
      const snapshot = await fetchPlan(planId);
      if (!isCurrentPlanView(epoch, planId)) return;
      setDraft(snapshot.draft);
      setOutcome(snapshot.execution);
      setHasUnsavedChanges(false);
      setInvalidatedByEdit(false);
      setEditingHandout(false);
      setShowHandoutPane(false);
      if (snapshot.execution?.status === "running") {
        setPublishing(true);
        try {
          const settled = await pollPublishUntilSettled(planId, "", snapshot.execution, 45, epoch);
          if (!settled || !isCurrentPlanView(epoch, planId)) return;
          void queryClient.invalidateQueries({ queryKey: ["kickoff", "plans"] });
          if (settled.status === "succeeded") {
            toast.success("Published to Trello, Google Calendar, and Dropbox.");
          } else if (settled.status === "partial_failure") {
            toast.warning("Publish stopped early: inspect completed and uncertain items below.");
          } else {
            setError({
              code: "provider_unavailable",
              title: "Publish is still running",
              guidance: "Use Check status below to refresh progress before starting anything new.",
              retryable: true,
              leftovers: [],
            });
          }
        } finally {
          if (isCurrentPlanView(epoch, planId)) setPublishing(false);
        }
      }
    } catch (err) {
      if (!isCurrentPlanView(epoch, planId)) return;
      setError(err instanceof KickoffApiError ? err.uiError : mapApiError({ code: "unknown" }));
    }
  }

  async function persistServerRevision(
    current: DraftPlan,
    epoch: number,
    editVersion: number,
  ): Promise<DraftPlan | null> {
    const planId = current.planId;
    if (!planId || current.serverRevision == null) return current;
    setSavingRevision(true);
    try {
      const snapshot = await savePlanRevision({
        planId,
        baseRevision: current.serverRevision,
        plan: current,
      });
      if (!isCurrentPlanView(epoch, planId) || editVersionRef.current !== editVersion) {
        return null;
      }
      setDraft(snapshot.draft);
      setOutcome(snapshot.execution);
      setHasUnsavedChanges(false);
      void queryClient.invalidateQueries({ queryKey: ["kickoff", "plans"] });
      return snapshot.draft;
    } finally {
      if (isCurrentPlanView(epoch, planId)) setSavingRevision(false);
    }
  }

  async function handleSaveChanges() {
    if (!draft || !isServerPlan || !draft.planId) return;
    const epoch = viewEpochRef.current;
    const planId = draft.planId;
    const editVersion = editVersionRef.current;
    setError(null);
    try {
      const saved = await persistServerRevision(draft, epoch, editVersion);
      if (!saved || !isCurrentPlanView(epoch, planId)) return;
      toast.success(`Saved revision ${saved.serverRevision}.`);
    } catch (err) {
      if (!isCurrentPlanView(epoch, planId)) return;
      setError(err instanceof KickoffApiError ? err.uiError : mapApiError({ code: "unknown" }));
    }
  }

  async function handleToggleApproval(checked: boolean) {
    if (!draft || !currentRevision) return;
    if (!isServerPlan) {
      if (checked) {
        setApprovedRevision(currentRevision);
        setInvalidatedByEdit(false);
      } else {
        setApprovedRevision(null);
      }
      return;
    }

    if (!checked || !draft.planId) return;

    const epoch = viewEpochRef.current;
    const planId = draft.planId;
    const editVersion = editVersionRef.current;
    setError(null);
    setApproving(true);
    try {
      const needsDestinationRebind =
        error?.code === "destination_unavailable" ||
        error?.code === "reconnect_required" ||
        (draft.destinations ?? []).some((dest) => !dest.id || !dest.label || !dest.accountId);
      const latest =
        hasUnsavedChanges || needsDestinationRebind
          ? await persistServerRevision(draft, epoch, editVersion)
          : draft;

      if (!latest || !isCurrentPlanView(epoch, planId) || editVersionRef.current !== editVersion) {
        return;
      }
      if (!latest.planId || latest.serverRevision == null || !latest.serverDigest) {
        throw new KickoffApiError(mapApiError({ code: "unknown" }));
      }
      const approved = await approvePlanRevision({
        planId: latest.planId,
        revision: latest.serverRevision,
        digest: latest.serverDigest,
        runId: latest.runId,
      });
      if (!isCurrentPlanView(epoch, planId) || editVersionRef.current !== editVersion) return;
      setDraft(approved.draft);
      setOutcome(approved.execution);
      setHasUnsavedChanges(false);
      setInvalidatedByEdit(false);
      void queryClient.invalidateQueries({ queryKey: ["kickoff", "plans"] });
    } catch (err) {
      if (!isCurrentPlanView(epoch, planId)) return;
      setError(err instanceof KickoffApiError ? err.uiError : mapApiError({ code: "unknown" }));
    } finally {
      if (isCurrentPlanView(epoch, planId)) setApproving(false);
    }
  }

  function updateTask(id: string, patch: Partial<PlannedTask>) {
    mutateDraft((current) => ({
      ...current,
      tasks: current.tasks.map((task) => (task.id === id ? { ...task, ...patch } : task)),
    }));
  }

  function addTask() {
    if (draft && draft.tasks.length >= 50) {
      toast.error("A plan can contain at most 50 Trello tasks.");
      return;
    }
    const seq = itemIdSeqRef.current;
    itemIdSeqRef.current += 1;
    mutateDraft((current) => ({
      ...current,
      tasks: [
        ...current.tasks,
        {
          id: `task-${Date.now()}-${seq}`,
          title: "New deliverable",
          owner: memberOptions[0] ?? "Unassigned",
          dueDate: tomorrowLocal(),
        },
      ],
    }));
  }

  function removeTask(id: string) {
    mutateDraft((current) => ({
      ...current,
      tasks: current.tasks.filter((task) => task.id !== id),
    }));
  }

  function updateEvent(id: string, patch: Partial<PlannedEvent>) {
    if (patch.start === "" || patch.end === "") {
      toast.error("Choose a valid date and time in " + getBrowserTimeZone() + ".");
      return;
    }
    mutateDraft((current) => ({
      ...current,
      events: current.events.map((item) => (item.id === id ? { ...item, ...patch } : item)),
    }));
  }

  function addEvent() {
    const day = tomorrowLocal();
    if (draft && draft.events.length >= 50) {
      toast.error("A plan can contain at most 50 Calendar milestones.");
      return;
    }
    const seq = itemIdSeqRef.current;
    itemIdSeqRef.current += 1;
    mutateDraft((current) => ({
      ...current,
      events: [
        ...current.events,
        {
          id: `event-${Date.now()}-${seq}`,
          title: "Team check-in",
          start: localTimeToIso(day, "15:00"),
          end: localTimeToIso(day, "15:45"),
        },
      ],
    }));
  }

  function removeEvent(id: string) {
    mutateDraft((current) => ({
      ...current,
      events: current.events.filter((item) => item.id !== id),
    }));
  }

  async function handlePublish() {
    if (!draft || !currentRevision || !isApproved) return;
    const epoch = viewEpochRef.current + 1;
    viewEpochRef.current = epoch;
    const planId = draft.planId ?? null;
    setError(null);
    setPublishing(true);
    try {
      if (previewMode) {
        const result = buildPreviewPublishOutcome(draft);
        setOutcome(result);
        toast.success("Published to Trello, Google Calendar, and Dropbox.");
        return;
      }

      if (!planId || draft.serverRevision == null) {
        setError({
          code: "approval_required",
          title: "Plan not saved on the server yet",
          guidance:
            "This draft is preview-only until the Agent saved-plan writer is enabled on the backend.",
          retryable: false,
          leftovers: [],
        });
        return;
      }

      activePlanIdRef.current = planId;
      const runId = draft.runId || activeRunId || (await createAgentRun());
      if (!isCurrentPlanView(epoch, planId)) return;
      setActiveRunId(runId);

      let initial: PublishOutcome;
      try {
        initial = await triggerAgentPublish({
          runId,
          planId,
          revision: draft.serverRevision,
        });
      } catch (publishErr) {
        if (!isCurrentPlanView(epoch, planId)) return;
        if (!isAmbiguousPublishError(publishErr)) throw publishErr;
        let recovered: Awaited<ReturnType<typeof fetchPlan>> | null = null;
        try {
          recovered = await fetchPlan(planId, runId);
        } catch {
          throw publishErr;
        }
        if (!isCurrentPlanView(epoch, planId)) return;
        if (!recovered.execution) throw publishErr;
        setDraft(recovered.draft);
        initial = recovered.execution;
      }
      if (!isCurrentPlanView(epoch, planId)) return;
      setOutcome(initial);

      const result = await pollPublishUntilSettled(planId, runId, initial, 45, epoch);
      if (!result || !isCurrentPlanView(epoch, planId)) return;

      void queryClient.invalidateQueries({ queryKey: ["kickoff", "plans"] });
      if (result.status === "succeeded") {
        toast.success("Published to Trello, Google Calendar, and Dropbox.");
      } else if (result.status === "partial_failure") {
        toast.warning("Publish stopped early: inspect completed and uncertain items below.");
      } else {
        setError({
          code: "provider_unavailable",
          title: "Publish is still running",
          guidance: "Use Check status below to refresh progress before starting anything new.",
          retryable: true,
          leftovers: [],
        });
      }
    } catch (err) {
      if (planId ? !isCurrentPlanView(epoch, planId) : !isCurrentView(epoch)) return;
      if (err instanceof KickoffApiError) {
        setError(err.uiError);
      } else {
        setError(mapApiError({ code: "unknown" }));
      }
    } finally {
      if (planId ? isCurrentPlanView(epoch, planId) : isCurrentView(epoch)) {
        setPublishing(false);
      }
    }
  }

  async function handleCheckPublishStatus() {
    if (!draft?.planId || publishing) return;
    const planId = draft.planId;
    const epoch = viewEpochRef.current + 1;
    viewEpochRef.current = epoch;
    activePlanIdRef.current = planId;
    setError(null);
    setPublishing(true);
    try {
      const snapshot = await fetchPlan(planId, draft.runId);
      if (!isCurrentPlanView(epoch, planId)) return;
      setDraft(snapshot.draft);
      if (!snapshot.execution) return;
      setOutcome(snapshot.execution);
      const settled = await pollPublishUntilSettled(
        planId,
        draft.runId,
        snapshot.execution,
        45,
        epoch,
      );
      if (!settled || !isCurrentPlanView(epoch, planId)) return;
      void queryClient.invalidateQueries({ queryKey: ["kickoff", "plans"] });
      if (settled.status === "succeeded") {
        toast.success("Published to Trello, Google Calendar, and Dropbox.");
      } else if (settled.status === "partial_failure") {
        toast.warning("Publish stopped early: inspect completed and uncertain items below.");
      } else {
        setError({
          code: "provider_unavailable",
          title: "Publish is still running",
          guidance: "Use Check status below to refresh progress before starting anything new.",
          retryable: true,
          leftovers: [],
        });
      }
    } catch (err) {
      if (!isCurrentPlanView(epoch, planId)) return;
      setError(err instanceof KickoffApiError ? err.uiError : mapApiError({ code: "unknown" }));
    } finally {
      if (isCurrentPlanView(epoch, planId)) setPublishing(false);
    }
  }

  async function handleCopyLinks() {
    if (!outcome) return;
    const lines = outcome.items.map((item) => {
      const safe = safeExternalUrl(item.url);
      return safe
        ? `- [${providerName(item.provider)}] ${item.title}: ${safe}`
        : `- [${providerName(item.provider)}] ${item.title} (${item.externalId ?? item.status})`;
    });
    try {
      await navigator.clipboard.writeText(lines.join("\n"));
      toast.success("Copied published links to clipboard.");
    } catch {
      toast.error("Clipboard access was blocked by the browser.");
    }
  }

  function resetToCompose() {
    viewEpochRef.current += 1;
    activePlanIdRef.current = null;
    setDraft(null);
    setOutcome(null);
    setApprovedRevision(null);
    setHasUnsavedChanges(false);
    setInvalidatedByEdit(false);
    setDrafting(false);
    setPublishing(false);
    setApproving(false);
    setSavingRevision(false);
    setActiveRunId(null);
    setAgentProgress(null);
    setClarificationInput("");
    setError(null);
    setEditingHandout(false);
  }

  function applySampleHandout() {
    setHandout(SAMPLE_HANDOUT);
    setSourceFilename("hw3-milestone-2.md");
    setMembersInput(SAMPLE_MEMBERS);
    setActiveRunId(null);
    setAgentProgress(null);
    setClarificationInput("");
    setError(null);
    setConfirmExampleOpen(false);
  }

  function handleTryExample() {
    if (hasCustomComposerInput) {
      setConfirmExampleOpen(true);
      return;
    }
    applySampleHandout();
  }

  function handleClarificationSubmit(event: FormEvent) {
    event.preventDefault();
    if (drafting || !clarificationInput.trim()) return;
    void handleDraft(clarificationInput);
  }

  // ---------------------------------------------------------------------------
  // STATE 1: COMPOSE DESK (No draft yet)
  // ---------------------------------------------------------------------------
  if (!draft) {
    return (
      <div className="flex flex-1 flex-col lg:flex-row">
        {/* Left pane: Handout & Team composer */}
        <section className="bg-rail/55 border-border flex flex-col border-b lg:w-[460px] lg:shrink-0 lg:border-r lg:border-b-0">
          <div className="border-border/80 flex h-13 items-center justify-between border-b px-6">
            <div className="flex items-center gap-2">
              <FileText className="text-muted-foreground size-3.5" />
              <span className="text-foreground text-[13px] font-semibold">Source handout</span>
              {sourceFilename ? (
                <span className="text-muted-foreground font-mono text-[11px]">
                  {sourceFilename}
                </span>
              ) : null}
            </div>
            <div className="flex items-center gap-2">
              <Button variant="ghost" size="sm" onClick={handleTryExample}>
                Try an example
              </Button>
              <label className="text-muted-foreground hover:text-foreground hover:bg-surface-subtle inline-flex h-7.5 cursor-pointer items-center gap-1.5 rounded-lg px-2 text-xs font-medium transition-colors">
                <Upload className="size-3.5" />
                <span>Upload</span>
                <input
                  type="file"
                  accept=".txt,.md,text/plain,text/markdown"
                  className="sr-only"
                  onChange={handleFileUpload}
                />
              </label>
            </div>
          </div>

          <div className="flex flex-1 flex-col gap-5 p-6">
            <div className="flex flex-1 flex-col gap-2">
              <label htmlFor="handout-input" className="sr-only">
                Assignment handout
              </label>
              <textarea
                id="handout-input"
                value={handout}
                onChange={(event) => {
                  setHandout(event.target.value);
                  if (!event.target.value.trim()) setSourceFilename(null);
                }}
                placeholder="Paste your syllabus, project prompt, or assignment deliverables here..."
                className="border-border bg-surface text-foreground placeholder:text-muted-foreground/70 focus:border-primary/50 focus:ring-primary/15 min-h-64 w-full flex-1 resize-none rounded-lg border p-3.5 text-[13.5px] leading-relaxed transition-shadow focus:ring-2 focus:outline-none"
              />
            </div>

            <div className="flex flex-col gap-2">
              <label
                htmlFor="members-input"
                className="text-muted-foreground text-[11px] font-medium tracking-wide uppercase"
              >
                Teammates (comma-separated)
              </label>
              <input
                id="members-input"
                type="text"
                value={membersInput}
                onChange={(event) => setMembersInput(event.target.value)}
                placeholder="Ka Pui, Niriti, Jim, Juno, Kristie"
                className="border-border bg-surface text-foreground placeholder:text-muted-foreground/70 focus:border-primary/50 focus:ring-primary/15 h-9 w-full rounded-lg border px-3 text-[13px] focus:ring-2 focus:outline-none"
              />
              {memberOptions.length > 0 ? (
                <div className="flex flex-wrap gap-1.5 pt-0.5">
                  {memberOptions.map((member) => (
                    <span
                      key={member}
                      className="border-border bg-surface text-foreground inline-flex items-center gap-1.5 rounded-full border py-0.5 pr-2.5 pl-1 text-xs"
                    >
                      <span
                        className={cn(
                          "flex size-4.5 items-center justify-center rounded-full text-[9.5px] font-semibold",
                          avatarToneClass(member),
                        )}
                      >
                        {getInitials(member)}
                      </span>
                      <span>{member}</span>
                    </span>
                  ))}
                </div>
              ) : null}
            </div>

            {agentProgress?.status === "awaiting_input" && agentProgress.message ? (
              <div className="border-primary/30 bg-primary-surface/50 flex flex-col gap-2.5 rounded-lg border p-3.5">
                <p className="text-foreground text-xs font-semibold">
                  Agent needs one quick detail
                </p>
                <p className="text-muted-foreground text-xs leading-relaxed">
                  {agentProgress.message}
                </p>
                <form onSubmit={handleClarificationSubmit} className="flex gap-2">
                  <input
                    aria-label="Clarification answer"
                    type="text"
                    value={clarificationInput}
                    onChange={(event) => setClarificationInput(event.target.value)}
                    placeholder="Reply with the missing date or detail..."
                    className="border-border bg-surface text-foreground focus:border-primary/50 h-8 flex-1 rounded-md border px-2.5 text-xs focus:outline-none"
                  />
                  <Button type="submit" size="sm" disabled={drafting || !clarificationInput.trim()}>
                    <Send />
                    Send
                  </Button>
                </form>
              </div>
            ) : null}

            {error ? (
              <Alert
                tone="destructive"
                title={error.title}
                description={error.guidance}
                action={
                  error.code === "unauthorized" ? (
                    <Link
                      to="/connections"
                      className="text-foreground hover:text-primary text-xs font-medium underline underline-offset-2"
                    >
                      Sign in
                    </Link>
                  ) : undefined
                }
              />
            ) : null}

            <div className="border-border/80 flex flex-wrap items-center justify-between gap-3 border-t pt-4">
              <p className="text-muted-foreground min-w-0 flex-1 text-xs">
                {signedOutLive
                  ? "Sign in with Google to draft, or turn on Demo workspace."
                  : "Drafts stay private until you approve."}
              </p>
              <div className="flex shrink-0 items-center gap-2">
                {drafting && activeRunId && !previewMode ? (
                  <Button variant="ghost" size="sm" onClick={() => void handleCancelDraft()}>
                    <X />
                    Cancel
                  </Button>
                ) : null}
                {signedOutLive ? (
                  <Link
                    to="/connections"
                    className="bg-primary text-primary-foreground hover:bg-primary-hover focus-visible:ring-primary/35 inline-flex h-9 shrink-0 items-center justify-center gap-1.5 rounded-lg px-3.5 text-[13px] font-medium whitespace-nowrap transition-[background-color,transform] duration-150 focus-visible:ring-2 focus-visible:outline-none motion-safe:active:scale-[0.96]"
                  >
                    <Sparkles className="size-3.5" />
                    Sign in to draft
                  </Link>
                ) : (
                  <Button
                    onClick={() => void handleDraft()}
                    disabled={drafting || !handout.trim()}
                    size="md"
                  >
                    <Sparkles />
                    {drafting ? "Drafting..." : "Draft team plan"}
                  </Button>
                )}
              </div>
            </div>
          </div>
        </section>

        {/* Right pane: Editorial workspace orientation */}
        <section className="flex flex-1 flex-col justify-between px-6 py-10 lg:px-12 lg:py-12">
          <div className="mx-auto flex w-full max-w-xl flex-col gap-10">
            <div className="flex flex-col gap-3">
              <p className="text-primary text-xs font-semibold tracking-wide uppercase">
                Syllabus-to-Plan Desk
              </p>
              <h1 className="text-foreground text-[28px] leading-[1.15] font-semibold tracking-[-0.03em]">
                Turn a group handout into a reviewed sprint in one pass.
              </h1>
              <p className="text-muted-foreground text-[14.5px] leading-relaxed">
                Paste a prompt on the left. Kickoff highlights extracted tasks and deadlines beside
                your plan so your team can edit owners and dates before anything touches Trello,
                Google Calendar, or Dropbox.
              </p>
            </div>

            <div className="border-border divide-border/80 divide-y border-y">
              <div className="flex items-center justify-between gap-4 py-3.5">
                <div className="flex items-center gap-3">
                  <span className="bg-trello size-2 rounded-full" />
                  <div>
                    <p className="text-foreground text-[13.5px] font-medium">Trello cards</p>
                    <p className="text-muted-foreground text-xs">
                      Actionable deliverables with owner and due date
                    </p>
                  </div>
                </div>
                <span className="text-muted-foreground font-mono text-xs">
                  {trelloDestinationLabel}
                </span>
              </div>

              <div className="flex items-center justify-between gap-4 py-3.5">
                <div className="flex items-center gap-3">
                  <span className="bg-calendar size-2 rounded-full" />
                  <div>
                    <p className="text-foreground text-[13.5px] font-medium">
                      Google Calendar milestones
                    </p>
                    <p className="text-muted-foreground text-xs">
                      Team check-ins and submission deadlines on your sprint strip
                    </p>
                  </div>
                </div>
                <span className="text-muted-foreground font-mono text-xs">{calendarTarget}</span>
              </div>

              <div className="flex items-center justify-between gap-4 py-3.5">
                <div className="flex items-center gap-3">
                  <span className="bg-dropbox size-2 rounded-full" />
                  <div>
                    <p className="text-foreground text-[13.5px] font-medium">Shared Dropbox plan</p>
                    <p className="text-muted-foreground text-xs">
                      Approved Markdown summary saved alongside your handout
                    </p>
                  </div>
                </div>
                <span className="text-muted-foreground font-mono text-xs">{dropboxTarget}</span>
              </div>
            </div>

            {!previewMode && (savedPlansQuery.data?.length ?? 0) > 0 ? (
              <div className="flex flex-col gap-2">
                <p className="text-muted-foreground text-[11px] font-semibold tracking-wide uppercase">
                  Recent saved plans
                </p>
                <div className="border-border divide-border/75 divide-y border-y">
                  {savedPlansQuery.data?.slice(0, 5).map((item) => (
                    <div
                      key={item.planId}
                      className="flex items-center justify-between gap-3 py-2.5"
                    >
                      <div className="min-w-0">
                        <p className="text-foreground truncate text-[13px] font-medium">
                          {item.assignmentTitle}
                        </p>
                        <p className="text-muted-foreground flex items-center gap-1.5 font-mono text-[11px]">
                          <Clock className="size-3" />
                          <span>rev-{item.revision}</span>
                          <span>•</span>
                          <span>
                            {item.executionStatus
                              ? item.executionStatus
                              : item.approved
                                ? "approved"
                                : "draft"}
                          </span>
                        </p>
                      </div>
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => void handleOpenSavedPlan(item.planId)}
                      >
                        Open
                      </Button>
                    </div>
                  ))}
                </div>
              </div>
            ) : null}

            {signedOutLive ? (
              <div className="bg-primary-surface/55 border-primary/25 flex flex-wrap items-center justify-between gap-3 rounded-lg border px-4 py-3">
                <div className="text-xs">
                  <p className="text-foreground font-semibold">Sign in to draft a team plan</p>
                  <p className="text-muted-foreground mt-0.5">
                    Sign in with Google to draft and save live plans, or turn on Demo workspace to
                    explore without an account. You can connect Calendar, Trello, and Dropbox later
                    before approving.
                  </p>
                </div>
                <div className="flex shrink-0 items-center gap-3">
                  <button
                    type="button"
                    onClick={() => setPreviewMode(true)}
                    className="text-muted-foreground hover:text-foreground cursor-pointer text-xs font-medium underline underline-offset-3"
                  >
                    Try demo
                  </button>
                  <Link
                    to="/connections"
                    className="text-primary hover:text-foreground text-xs font-medium underline underline-offset-3"
                  >
                    Sign in
                  </Link>
                </div>
              </div>
            ) : (previewMode || session.authenticated) && missingConnections.length > 0 ? (
              <div className="bg-warning-surface/70 border-warning/25 flex items-center justify-between gap-3 rounded-lg border px-4 py-3">
                <div className="text-xs">
                  <p className="text-warning font-semibold">
                    {missingConnections.length} app
                    {missingConnections.length === 1 ? "" : "s"} not ready for publishing
                  </p>
                  <p className="text-muted-foreground mt-0.5">
                    You can draft now and connect{" "}
                    {missingConnections.map((c) => providerName(c.provider)).join(", ")} before
                    approving.
                  </p>
                </div>
                <Link
                  to="/connections"
                  className="text-foreground hover:text-primary shrink-0 text-xs font-medium underline underline-offset-3"
                >
                  Open apps
                </Link>
              </div>
            ) : null}
          </div>
        </section>

        <ConfirmDialog
          open={confirmExampleOpen}
          onOpenChange={setConfirmExampleOpen}
          title="Replace current handout?"
          description="Loading the sample will replace the handout and teammates you entered."
          confirmLabel="Load example"
          onConfirm={applySampleHandout}
        />
      </div>
    );
  }

  const sprintColumns = buildSprintColumns(draft);
  const totalPublishItems = draft.tasks.length + draft.events.length + 1;
  const handoutLines = handout.split("\n");

  // ---------------------------------------------------------------------------
  // STATE 2 & 3: SYLLABUS-TO-PLAN DESK (Review/Approve OR Published Receipt)
  // ---------------------------------------------------------------------------
  return (
    <div className="flex min-h-[calc(100dvh-5.5rem)] flex-1 flex-col lg:min-h-dvh xl:flex-row">
      {/* Left pane: Persistent highlighted Source Handout */}
      {showHandoutPane ? (
        <aside className="bg-rail/60 border-border flex flex-col border-b xl:w-[340px] xl:shrink-0 xl:border-r xl:border-b-0">
          <div className="border-border/80 flex h-13 items-center justify-between border-b px-5">
            <div className="flex min-w-0 items-center gap-2">
              <FileText className="text-muted-foreground size-3.5 shrink-0" />
              <span className="text-foreground truncate text-xs font-semibold">
                {sourceFilename ?? "Source handout"}
              </span>
            </div>
            <div className="flex items-center gap-1">
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setEditingHandout((value) => !value)}
              >
                {editingHandout ? "Done" : "Edit"}
              </Button>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setShowHandoutPane(false)}
                aria-label="Hide handout"
                className="px-1.5"
              >
                <PanelLeftClose />
              </Button>
            </div>
          </div>

          {editingHandout ? (
            <div className="flex flex-1 flex-col gap-3 p-5">
              <textarea
                aria-label="Edit source handout"
                value={handout}
                onChange={(event) => setHandout(event.target.value)}
                className="border-border bg-surface text-foreground focus:border-primary/50 min-h-64 flex-1 resize-none rounded-lg border p-3 text-xs leading-relaxed focus:outline-none"
              />
              <input
                aria-label="Edit teammates"
                type="text"
                value={membersInput}
                onChange={(event) => setMembersInput(event.target.value)}
                className="border-border bg-surface text-foreground focus:border-primary/50 h-8 rounded-lg border px-2.5 text-xs focus:outline-none"
              />
              <Button size="sm" onClick={() => void handleDraft()} disabled={drafting}>
                <RotateCcw />
                {drafting ? "Re-drafting..." : "Re-draft plan"}
              </Button>
            </div>
          ) : (
            <>
              <div className="flex-1 overflow-y-auto px-5 py-4 text-[12.5px]">
                <div className="flex flex-col gap-1.5">
                  {handoutLines.map((line, idx) => renderHighlightedLine(line, idx))}
                </div>
              </div>
              <div className="border-border/80 text-muted-foreground flex flex-wrap items-center gap-3 border-t px-5 py-2.5 text-[11px]">
                <span className="inline-flex items-center gap-1.5">
                  <span className="bg-trello-surface border-trello/40 inline-block h-2.5 w-3 rounded-[2px] border" />
                  Extracted task
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="bg-calendar-surface border-calendar/40 inline-block h-2.5 w-3 rounded-[2px] border" />
                  Extracted date
                </span>
              </div>
            </>
          )}
        </aside>
      ) : null}

      {/* Right pane: Team Plan Workspace + Docked Approval Bar */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Top contextual toolbar */}
        <div className="border-border/80 flex h-13 items-center justify-between gap-3 border-b px-6 lg:px-8">
          <div className="flex min-w-0 items-center gap-2">
            {!showHandoutPane ? (
              <Button
                variant="outline"
                size="sm"
                onClick={() => setShowHandoutPane(true)}
                className="mr-1"
              >
                <PanelLeftOpen />
                Handout
              </Button>
            ) : null}
            <span className="text-muted-foreground text-xs">Plans</span>
            <span className="text-border-strong text-xs">/</span>
            <span className="text-foreground truncate text-xs font-medium">
              {draft.assignmentTitle}
            </span>
            {outcome ? (
              <Badge
                tone={
                  outcome.status === "succeeded"
                    ? "success"
                    : outcome.status === "running"
                      ? "neutral"
                      : "warning"
                }
              >
                {outcome.status === "succeeded"
                  ? "Published"
                  : outcome.status === "running"
                    ? "Publishing..."
                    : "Needs attention"}
              </Badge>
            ) : (
              <Badge tone="neutral">Draft</Badge>
            )}
          </div>

          <div className="flex shrink-0 items-center gap-3">
            <div className="hidden items-center gap-1 sm:flex" aria-label="Team members">
              {memberOptions.slice(0, 5).map((member) => (
                <span
                  key={member}
                  title={member}
                  className={cn(
                    "flex size-6 items-center justify-center rounded-full text-[10px] font-semibold",
                    avatarToneClass(member),
                  )}
                >
                  {getInitials(member)}
                </span>
              ))}
            </div>
            <Button variant="ghost" size="sm" onClick={resetToCompose}>
              New plan
            </Button>
          </div>
        </div>

        {outcome ? (
          /* PUBLISHED RECEIPT VIEW */
          <div className="flex-1 overflow-y-auto px-6 py-7 lg:px-8">
            <div className="mx-auto flex max-w-3xl flex-col gap-6">
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div className="flex items-start gap-3">
                  <span
                    className={cn(
                      "mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-full",
                      outcome.status === "succeeded"
                        ? "bg-success-surface text-success"
                        : "bg-warning-surface text-warning",
                    )}
                  >
                    {outcome.status === "succeeded" ? (
                      <CheckCircle2 className="size-4.5" />
                    ) : (
                      <AlertTriangle className="size-4.5" />
                    )}
                  </span>
                  <div>
                    <h1 className="text-foreground text-xl font-semibold tracking-[-0.025em]">
                      {outcome.status === "succeeded"
                        ? "Your team plan is live"
                        : outcome.status === "running"
                          ? "Publishing your approved plan..."
                          : "Publish stopped before completion"}
                    </h1>
                    <p className="text-muted-foreground mt-0.5 text-sm">
                      Approved revision{" "}
                      <code className="bg-surface-subtle text-foreground rounded px-1.5 py-0.5 font-mono text-xs">
                        {outcome.revision}
                      </code>
                    </p>
                  </div>
                </div>

                <div className="flex items-center gap-2">
                  {outcome.status === "running" && !publishing && draft.planId ? (
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => void handleCheckPublishStatus()}
                    >
                      <RotateCcw />
                      Check status
                    </Button>
                  ) : null}
                  <Button variant="outline" size="sm" onClick={() => void handleCopyLinks()}>
                    <Copy />
                    Copy links
                  </Button>
                  <Button variant="primary" size="sm" onClick={resetToCompose}>
                    Start another plan
                  </Button>
                </div>
              </div>

              {error ? (
                <Alert
                  tone="destructive"
                  title={error.title}
                  description={error.guidance}
                  action={
                    outcome.status === "running" && draft.planId ? (
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={publishing}
                        onClick={() => void handleCheckPublishStatus()}
                      >
                        Check status
                      </Button>
                    ) : undefined
                  }
                />
              ) : null}

              {outcome.status === "partial_failure" && (outcome.failureCode || outcome.failedStep)
                ? (() => {
                    const mappedFailure = mapApiError({
                      code: outcome.failureCode,
                      step: outcome.failedStep,
                      leftovers: outcome.leftovers,
                    });
                    return (
                      <Alert
                        tone="destructive"
                        title={mappedFailure.title}
                        description={mappedFailure.guidance}
                        action={
                          mappedFailure.reconnectProvider ? (
                            <Link
                              to="/connections"
                              className="text-foreground hover:text-primary text-xs font-medium underline underline-offset-2"
                            >
                              Open apps
                            </Link>
                          ) : undefined
                        }
                      />
                    );
                  })()
                : null}

              {outcome.leftovers.length > 0 ? (
                <Alert
                  tone="warning"
                  title="Items to verify before continuing"
                  description="Kickoff never auto-retries uncertain writes. Inspect these records before starting a new plan."
                >
                  <ul className="mt-1 flex flex-col gap-1.5 text-xs">
                    {outcome.leftovers.map((item, idx) => (
                      <li
                        key={`${item.kind}-${item.id ?? item.path ?? idx}`}
                        className="flex flex-wrap items-center gap-2"
                      >
                        <Badge tone={item.state === "uncertain" ? "warning" : "neutral"}>
                          {item.state}
                        </Badge>
                        <span className="font-medium capitalize">{item.kind}</span>
                        <code className="font-mono text-[11px]">
                          {item.path ?? item.id ?? "unassigned"}
                        </code>
                      </li>
                    ))}
                  </ul>
                </Alert>
              ) : null}

              <div className="border-border divide-border/80 divide-y border-y">
                {outcome.items.map((item) => {
                  const safe = safeExternalUrl(item.url);
                  return (
                    <div
                      key={item.id}
                      className="flex flex-wrap items-center justify-between gap-3 py-3"
                    >
                      <div className="flex min-w-0 items-center gap-3">
                        <span
                          className={cn(
                            "size-2 shrink-0 rounded-full",
                            providerDotClass(item.provider),
                          )}
                        />
                        <div className="min-w-0">
                          <p className="text-foreground truncate text-[13.5px] font-medium">
                            {item.title}
                          </p>
                          <p className="text-muted-foreground font-mono text-[11px]">
                            {providerName(item.provider)}
                            {item.externalId ? ` · ${item.externalId}` : ""}
                          </p>
                        </div>
                      </div>

                      <div className="flex items-center gap-2.5">
                        <Badge
                          tone={
                            item.status === "created"
                              ? "success"
                              : item.status === "pending"
                                ? "neutral"
                                : item.status === "uncertain"
                                  ? "warning"
                                  : "destructive"
                          }
                        >
                          {item.status}
                        </Badge>
                        {safe ? (
                          <a
                            href={safe}
                            target="_blank"
                            rel="noreferrer noopener"
                            className="text-primary hover:text-foreground inline-flex items-center gap-1 text-xs font-medium"
                          >
                            Open
                            <ArrowUpRight className="size-3.5" />
                          </a>
                        ) : null}
                      </div>
                    </div>
                  );
                })}
              </div>

              {outcome.summaryMarkdown ? (
                <div className="flex flex-col gap-2">
                  <p className="text-muted-foreground text-xs font-medium">Saved Dropbox summary</p>
                  <pre className="border-border bg-rail text-foreground overflow-x-auto rounded-lg border p-4 font-mono text-xs leading-relaxed">
                    {outcome.summaryMarkdown}
                  </pre>
                </div>
              ) : null}
            </div>
          </div>
        ) : (
          /* REVIEW & EDIT DESK */
          <>
            <div className="flex-1 overflow-y-auto px-6 py-6 lg:px-8">
              <fieldset
                disabled={savingRevision || approving || publishing || drafting}
                className="mx-auto flex max-w-5xl flex-col gap-6 border-0 p-0"
              >
                {/* Plan Title + Destination line */}
                <div className="flex flex-col gap-1">
                  <InlineWrapInput
                    aria-label="Assignment title"
                    value={draft.assignmentTitle}
                    onChange={(event) =>
                      mutateDraft((current) => ({
                        ...current,
                        assignmentTitle: event.target.value,
                      }))
                    }
                    className="text-foreground text-[22px] font-semibold tracking-[-0.025em]"
                  />
                  <p className="text-muted-foreground text-xs">
                    Saving to{" "}
                    <span className="text-foreground font-medium">{trelloDestinationLabel}</span>,{" "}
                    <span className="text-foreground font-medium">{calendarTarget}</span>, and{" "}
                    <span className="text-foreground font-mono text-[11.5px]">
                      {draft.dropboxPath || "Choose a Dropbox folder"}
                    </span>
                  </p>
                </div>

                {error ? (
                  <Alert
                    tone="destructive"
                    title={error.title}
                    description={error.guidance}
                    action={
                      error.code === "conflict" && draft.planId ? (
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => void handleOpenSavedPlan(draft.planId!)}
                        >
                          Reload latest
                        </Button>
                      ) : undefined
                    }
                  />
                ) : null}

                {/* 5-Day Sprint Strip */}
                <section aria-label="Sprint timeline">
                  <div className="border-border grid grid-cols-2 overflow-hidden rounded-lg border sm:grid-cols-5">
                    {sprintColumns.map((col, idx) => (
                      <div
                        key={col.isoDate}
                        className={cn(
                          "border-border/80 flex min-h-24 flex-col gap-1.5 p-2.5",
                          idx > 0 ? "border-t sm:border-t-0 sm:border-l" : "",
                          col.isDueDay
                            ? "bg-primary-surface/55 col-span-2 sm:col-span-1"
                            : "bg-surface",
                        )}
                      >
                        <div className="flex items-baseline justify-between gap-1">
                          <span
                            className={cn(
                              "text-[11px] font-medium",
                              col.isDueDay ? "text-primary font-semibold" : "text-muted-foreground",
                            )}
                          >
                            {col.weekday}
                          </span>
                          <span
                            className={cn(
                              "font-mono text-[11px] tabular-nums",
                              col.isDueDay ? "text-primary font-semibold" : "text-muted-foreground",
                            )}
                          >
                            {col.isDueDay ? `${col.dayNum} Due` : col.dayNum}
                          </span>
                        </div>

                        <div className="flex flex-col gap-1">
                          {col.tasks.map((task) => (
                            <div
                              key={task.id}
                              title={`${task.title} (${task.owner})`}
                              className="bg-trello-surface text-trello truncate rounded px-1.5 py-0.5 text-[11px] font-medium"
                            >
                              {task.title}
                            </div>
                          ))}
                          {col.events.map((event) => (
                            <div
                              key={event.id}
                              title={event.title}
                              className="bg-calendar-surface text-calendar truncate rounded px-1.5 py-0.5 text-[11px] font-medium"
                            >
                              {formatCompactTime(event.start)} {event.title}
                            </div>
                          ))}
                          {col.tasks.length === 0 && col.events.length === 0 ? (
                            <span className="text-muted-foreground/55 text-[11px]">Open</span>
                          ) : null}
                        </div>
                      </div>
                    ))}
                  </div>
                </section>

                {/* Unboxed 2-column Trello + Calendar/Dropbox grid */}
                <div className="grid grid-cols-1 gap-8 xl:grid-cols-2">
                  {/* Column 1: Trello cards */}
                  <section aria-label="Trello cards" className="flex flex-col">
                    <div className="border-border flex items-center justify-between border-b pb-2.5">
                      <div className="flex items-center gap-2">
                        <span className="bg-trello size-2 rounded-full" />
                        <h2 className="text-foreground text-[13px] font-semibold">
                          Trello cards ({draft.tasks.length})
                        </h2>
                      </div>
                      <Button variant="ghost" size="sm" onClick={addTask}>
                        <Plus />
                        Add
                      </Button>
                    </div>

                    {!previewMode && (trelloListsQuery.data?.length ?? 0) > 0 ? (
                      <div className="border-border/75 flex items-center justify-between gap-2 border-b py-2">
                        <label
                          htmlFor="plan-trello-list"
                          className="text-muted-foreground text-xs font-medium"
                        >
                          Target list
                        </label>
                        <select
                          id="plan-trello-list"
                          aria-label="Trello destination list"
                          value={draft.trelloListId ?? ""}
                          onChange={(event) =>
                            mutateDraft((current) => ({
                              ...current,
                              trelloListId: event.target.value || null,
                            }))
                          }
                          className="border-border bg-surface text-foreground focus:border-primary/50 h-7.5 max-w-xs rounded-md border px-2 text-xs focus:outline-none"
                        >
                          <option value="">Choose a Trello list...</option>
                          {trelloListsQuery.data?.map((list) => (
                            <option key={list.id} value={list.id}>
                              {list.label}
                            </option>
                          ))}
                        </select>
                      </div>
                    ) : null}

                    <div className="divide-border/75 divide-y">
                      {draft.tasks.map((task, idx) => (
                        <div key={task.id} className="group flex items-start gap-2.5 py-2.5">
                          <span
                            aria-hidden="true"
                            className="border-border-strong mt-1.5 flex size-3.5 shrink-0 rounded-[3px] border"
                          />
                          <div className="min-w-0 flex-1">
                            <InlineWrapInput
                              aria-label={`Task ${idx + 1} title`}
                              value={task.title}
                              onChange={(event) =>
                                updateTask(task.id, { title: event.target.value })
                              }
                              className="font-medium"
                            />
                            <div className="mt-1 flex flex-wrap items-center gap-2">
                              <span
                                className={cn(
                                  "flex size-4.5 shrink-0 items-center justify-center rounded-full text-[9px] font-semibold",
                                  avatarToneClass(task.owner),
                                )}
                              >
                                {getInitials(task.owner)}
                              </span>
                              <InlineSelect
                                aria-label={`Task ${idx + 1} owner`}
                                value={task.owner}
                                onChange={(event) =>
                                  updateTask(task.id, { owner: event.target.value })
                                }
                              >
                                {Array.from(new Set([...memberOptions, task.owner])).map((name) => (
                                  <option key={name} value={name}>
                                    {name}
                                  </option>
                                ))}
                              </InlineSelect>
                              <span className="text-muted-foreground text-[11px]">Due</span>
                              <InlineDateInput
                                aria-label={`Task ${idx + 1} due date`}
                                type="date"
                                value={task.dueDate}
                                onChange={(event) =>
                                  updateTask(task.id, { dueDate: event.target.value })
                                }
                              />
                            </div>
                          </div>
                          <button
                            type="button"
                            aria-label={`Remove task ${idx + 1}`}
                            onClick={() => removeTask(task.id)}
                            className="text-muted-foreground/60 hover:text-destructive mt-1 cursor-pointer rounded p-1 opacity-0 transition-opacity group-focus-within:opacity-100 group-hover:opacity-100"
                          >
                            <Trash2 className="size-3.5" />
                          </button>
                        </div>
                      ))}
                    </div>
                  </section>

                  {/* Column 2: Calendar milestones + Shared Dropbox doc */}
                  <div className="flex flex-col gap-6">
                    <section aria-label="Calendar milestones" className="flex flex-col">
                      <div className="border-border flex items-center justify-between border-b pb-2.5">
                        <div className="flex items-center gap-2">
                          <span className="bg-calendar size-2 rounded-full" />
                          <h2 className="text-foreground text-[13px] font-semibold">
                            Calendar milestones ({draft.events.length})
                          </h2>
                        </div>
                        <Button variant="ghost" size="sm" onClick={addEvent}>
                          <Plus />
                          Add
                        </Button>
                      </div>

                      <div className="divide-border/75 divide-y">
                        <p className="text-muted-foreground py-2 text-xs">
                          Local time ({getBrowserTimeZone().replaceAll("_", " ")})
                        </p>
                        {draft.events.map((item, idx) => {
                          const startParts = localTimeParts(item.start);
                          const endParts = localTimeParts(item.end);
                          const duration = formatDuration(item.start, item.end);

                          return (
                            <div key={item.id} className="group flex items-start gap-2.5 py-2.5">
                              <Calendar className="text-calendar mt-1.5 size-3.5 shrink-0" />
                              <div className="min-w-0 flex-1">
                                <div className="flex items-start justify-between gap-2">
                                  <InlineWrapInput
                                    aria-label={`Milestone ${idx + 1} title`}
                                    value={item.title}
                                    onChange={(event) =>
                                      updateEvent(item.id, { title: event.target.value })
                                    }
                                    className="font-medium"
                                  />
                                  {duration ? (
                                    <span className="bg-calendar-surface text-calendar shrink-0 rounded px-1.5 py-0.5 font-mono text-[10.5px] font-medium tabular-nums">
                                      {duration}
                                    </span>
                                  ) : (
                                    <span role="alert" className="text-destructive text-xs">
                                      End must follow start.
                                    </span>
                                  )}
                                </div>
                                <div className="mt-1 flex flex-wrap items-center gap-1">
                                  <span className="text-muted-foreground w-7 text-xs">Start</span>
                                  <InlineDateInput
                                    aria-label={`Milestone ${idx + 1} date`}
                                    type="date"
                                    value={startParts.date}
                                    onChange={(event) =>
                                      updateEvent(item.id, {
                                        start: localTimeToIso(event.target.value, startParts.time),
                                        end: localTimeToIso(
                                          addCalendarDays(
                                            event.target.value,
                                            (Date.parse(endParts.date) -
                                              Date.parse(startParts.date)) /
                                              86_400_000,
                                          ),
                                          endParts.time,
                                        ),
                                      })
                                    }
                                  />
                                  <InlineDateInput
                                    aria-label={`Milestone ${idx + 1} start time`}
                                    type="time"
                                    value={startParts.time}
                                    onChange={(event) =>
                                      updateEvent(item.id, {
                                        start: localTimeToIso(startParts.date, event.target.value),
                                      })
                                    }
                                  />
                                </div>
                                <div className="mt-1 flex flex-wrap items-center gap-1">
                                  <span className="text-muted-foreground w-7 text-xs">End</span>
                                  <InlineDateInput
                                    aria-label={`Milestone ${idx + 1} end date`}
                                    type="date"
                                    value={endParts.date}
                                    onChange={(event) =>
                                      updateEvent(item.id, {
                                        end: localTimeToIso(event.target.value, endParts.time),
                                      })
                                    }
                                  />
                                  <InlineDateInput
                                    aria-label={`Milestone ${idx + 1} end time`}
                                    type="time"
                                    value={endParts.time}
                                    onChange={(event) =>
                                      updateEvent(item.id, {
                                        end: localTimeToIso(endParts.date, event.target.value),
                                      })
                                    }
                                  />
                                </div>
                              </div>
                              <button
                                type="button"
                                aria-label={`Remove milestone ${idx + 1}`}
                                onClick={() => removeEvent(item.id)}
                                className="text-muted-foreground hover:text-destructive mt-1 cursor-pointer rounded p-1"
                              >
                                <Trash2 className="size-3.5" />
                              </button>
                            </div>
                          );
                        })}
                      </div>
                    </section>

                    {/* Shared Dropbox doc */}
                    <section aria-label="Shared Dropbox doc" className="flex flex-col gap-2">
                      <div className="border-border flex items-center justify-between border-b pb-2.5">
                        <div className="flex items-center gap-2">
                          <span className="bg-dropbox size-2 rounded-full" />
                          <h2 className="text-foreground text-[13px] font-semibold">
                            Shared Dropbox doc
                          </h2>
                        </div>
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={() => setShowMarkdownPreview((value) => !value)}
                        >
                          <FileCode2 />
                          {showMarkdownPreview ? "Hide preview" : "Preview"}
                        </Button>
                      </div>

                      <div className="bg-rail/70 border-border flex items-center gap-2 rounded-lg border px-3 py-2">
                        <FolderOpen className="text-dropbox size-3.5 shrink-0" />
                        <InlineTextInput
                          aria-label="Dropbox summary folder"
                          placeholder="/Apps/Kickoff"
                          value={draft.dropboxPath}
                          onChange={(event) =>
                            mutateDraft((current) => ({
                              ...current,
                              dropboxPath: event.target.value,
                            }))
                          }
                          className="font-mono text-xs"
                        />
                      </div>

                      {showMarkdownPreview && currentRevision ? (
                        <pre className="border-border bg-rail text-foreground overflow-x-auto rounded-lg border p-3.5 font-mono text-[11.5px] leading-relaxed">
                          {renderSummaryPreview(draft, currentRevision)}
                        </pre>
                      ) : null}
                    </section>
                  </div>
                </div>
              </fieldset>
            </div>

            {/* Docked bottom Approval Bar */}
            <div className="border-border bg-surface/95 sticky bottom-0 z-20 border-t px-6 py-3.5 backdrop-blur-md lg:px-8">
              <div className="mx-auto flex max-w-5xl flex-col gap-2.5">
                {invalidatedByEdit ? (
                  <output className="bg-warning-surface text-warning border-warning/25 inline-flex w-fit items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs font-medium">
                    <AlertTriangle className="size-3.5 shrink-0" />
                    Plan edited: confirm again before publishing.
                  </output>
                ) : null}

                {missingConnections.length > 0 ? (
                  <div className="bg-warning-surface/80 text-warning border-warning/25 flex flex-wrap items-center justify-between gap-2 rounded-md border px-3 py-1.5 text-xs">
                    <span>
                      Connect {missingConnections.map((c) => providerName(c.provider)).join(", ")}{" "}
                      before publishing.
                    </span>
                    <Link to="/connections" className="font-semibold underline underline-offset-2">
                      Manage apps
                    </Link>
                  </div>
                ) : null}

                <div className="flex flex-wrap items-center justify-between gap-3">
                  <label className="flex cursor-pointer items-center gap-2.5 text-[13px]">
                    <input
                      type="checkbox"
                      checked={isApproved}
                      disabled={
                        invalidMilestone ||
                        approving ||
                        savingRevision ||
                        publishing ||
                        drafting ||
                        (isServerPlan && isApproved)
                      }
                      onChange={(event) => void handleToggleApproval(event.target.checked)}
                      aria-label={`Approve ${draft.tasks.length} Trello tasks, ${draft.events.length} calendar events, and 1 Dropbox summary`}
                      className="accent-primary size-4 rounded"
                    />
                    <span className="text-foreground">
                      {approving
                        ? "Recording approval..."
                        : isServerPlan && isApproved
                          ? "Approved for publishing (any edit requires fresh approval):"
                          : "I reviewed this plan against the handout and approve publishing"}{" "}
                      <span className="font-medium tabular-nums">{totalPublishItems} items</span>
                    </span>
                    {currentRevision ? (
                      <code className="bg-surface-subtle text-muted-foreground hidden rounded px-1.5 py-0.5 font-mono text-[11px] sm:inline">
                        {currentRevision}
                      </code>
                    ) : null}
                  </label>

                  <div className="flex items-center gap-2">
                    {isServerPlan &&
                    (hasUnsavedChanges ||
                      error?.code === "destination_unavailable" ||
                      error?.code === "reconnect_required") ? (
                      <Button
                        variant="outline"
                        size="md"
                        disabled={
                          invalidMilestone || savingRevision || approving || publishing || drafting
                        }
                        onClick={() => void handleSaveChanges()}
                      >
                        <Save />
                        {savingRevision ? "Saving..." : "Save changes"}
                      </Button>
                    ) : null}
                    <Button
                      onClick={() => void handlePublish()}
                      disabled={
                        invalidMilestone ||
                        !isApproved ||
                        publishing ||
                        approving ||
                        savingRevision ||
                        drafting ||
                        missingConnections.length > 0
                      }
                      size="md"
                    >
                      <Check />
                      {publishing ? "Publishing..." : "Publish plan"}
                    </Button>
                  </div>
                </div>
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
