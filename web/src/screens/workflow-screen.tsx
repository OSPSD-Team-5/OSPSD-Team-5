import { useQuery } from "@tanstack/react-query";
import { Calendar, CheckCircle2, Copy, Zap } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { toast } from "sonner";

import { fetchTrelloLists, KickoffApiError, runScheduledIssueWorkflow } from "@/api/client";
import type { ScheduledIssueResponse } from "@/api/types";
import { useAppContext } from "@/components/app-context";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { mapApiError, type MappedUiError } from "@/lib/errors";
import {
  getBrowserTimeZone,
  tomorrowLocal,
  localTimeToIso,
  formatDuration,
  normalizeSummaryFolder,
  localTimeParts,
} from "@/lib/utils";

export function WorkflowScreen() {
  const { previewMode, session } = useAppContext();

  const [title, setTitle] = useState("Kickoff team check-in");
  const [date, setDate] = useState(tomorrowLocal);
  const [startTime, setStartTime] = useState("15:00");
  const [endTime, setEndTime] = useState("15:30");
  const [trelloListId, setTrelloListId] = useState("");
  const [summaryFolder, setSummaryFolder] = useState("/Apps/Kickoff");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<MappedUiError | null>(null);
  const [result, setResult] = useState<ScheduledIssueResponse | null>(null);
  const contextKey = `${previewMode ? "demo" : "live"}:${session.authenticated ? (session.user?.id ?? "auth") : "anon"}`;
  const [prevContextKey, setPrevContextKey] = useState(contextKey);
  const epochRef = useRef(0);
  const prevEpochKeyRef = useRef(contextKey);

  if (prevContextKey !== contextKey) {
    setPrevContextKey(contextKey);
    setError(null);
    setResult(null);
    setSubmitting(false);
  }

  useEffect(() => {
    if (prevEpochKeyRef.current !== contextKey) {
      prevEpochKeyRef.current = contextKey;
      epochRef.current += 1;
    }
    return () => {
      epochRef.current += 1;
    };
  }, [contextKey]);

  const trelloConnected =
    !previewMode &&
    session.authenticated &&
    session.connections.some((c) => c.provider === "trello" && c.status === "connected");

  const trelloListsQuery = useQuery({
    queryKey: ["kickoff", "trello-lists"],
    queryFn: fetchTrelloLists,
    enabled: trelloConnected,
    retry: false,
  });

  const trelloLists = trelloListsQuery.data ?? [];
  const matchedTrelloList =
    trelloLists.find((item) => item.id === trelloListId) ?? trelloLists[0] ?? null;
  const effectiveTrelloListId = matchedTrelloList?.id ?? "";
  const normalizedFolder = normalizeSummaryFolder(summaryFolder);
  const requireM2Destinations = !previewMode && session.authenticated;
  const useM2Route = requireM2Destinations;
  const missingM2Destinations =
    requireM2Destinations &&
    (!effectiveTrelloListId || !normalizedFolder || normalizedFolder === "/");

  const startIso = localTimeToIso(date, startTime);
  const endIso = localTimeToIso(date, endTime);
  const duration = formatDuration(startIso, endIso);
  const invalidTimeRange = !duration;

  const trelloTarget =
    matchedTrelloList?.label ??
    session.connections.find((c) => c.provider === "trello")?.targetLabel ??
    "Selected Trello list";
  const calendarTarget =
    session.connections.find((c) => c.provider === "calendar")?.targetLabel ?? "Primary calendar";
  const dropboxTarget =
    normalizedFolder ||
    session.connections.find((c) => c.provider === "dropbox")?.targetLabel ||
    "/Apps/Kickoff";

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (submitting || !title.trim() || invalidTimeRange || missingM2Destinations) return;

    const epoch = epochRef.current;
    setError(null);
    setResult(null);
    setSubmitting(true);
    try {
      const cleanTitle = title.trim();
      const created: ScheduledIssueResponse = previewMode
        ? {
            issue: { id: "6749a0000000000000000001", title: cleanTitle },
            event: { id: "evt_preview_01", title: cleanTitle, start: startIso, end: endIso },
            summary: {
              id: `/Apps/Kickoff/scheduled-issue-preview.md`,
              markdown: `# ${cleanTitle}\n\n- Scheduled: ${startIso} to ${endIso}\n- Saved in demo workspace (no provider writes sent).`,
            },
          }
        : await runScheduledIssueWorkflow({
            title: cleanTitle,
            start: startIso,
            end: endIso,
            ...(useM2Route
              ? {
                  trello_list_id: effectiveTrelloListId,
                  summary_folder: normalizedFolder,
                }
              : {}),
          });
      if (epoch !== epochRef.current) return;
      setResult(created);
      toast.success(
        previewMode
          ? "Previewed scheduled item locally (demo workspace)."
          : "Scheduled across Trello, Google Calendar, and Dropbox.",
      );
    } catch (err) {
      if (epoch !== epochRef.current) return;
      if (err instanceof KickoffApiError) {
        setError(err.uiError);
      } else {
        setError(mapApiError({ code: "unknown" }));
      }
    } finally {
      if (epoch === epochRef.current) setSubmitting(false);
    }
  }

  async function copyReceiptIds() {
    if (!result) return;
    const text = [
      `Trello card: ${result.issue.id} (${result.issue.title})`,
      `Calendar event: ${result.event.id} (${result.event.start} -> ${result.event.end})`,
      `Dropbox summary: ${result.summary.id}`,
    ].join("\n");
    try {
      await navigator.clipboard.writeText(text);
      toast.success("Copied record IDs.");
    } catch {
      toast.error("Clipboard access was blocked.");
    }
  }

  return (
    <div className="flex flex-1 flex-col">
      <div className="border-border/80 flex h-13 items-center justify-between border-b px-6 lg:px-8">
        <div className="flex items-center gap-2">
          <span className="text-foreground text-[13px] font-semibold">Quick schedule</span>
          <span className="text-muted-foreground text-xs">Direct 3-app workflow</span>
        </div>
        <span className="text-muted-foreground font-mono text-[11px]">
          {useM2Route ? "POST /api/workflows/scheduled-issues" : "POST /workflows/scheduled-issues"}
        </span>
      </div>

      <div className="flex flex-1 flex-col lg:flex-row">
        {/* Left pane: Focused hairline form */}
        <section className="bg-rail/55 border-border flex flex-col border-b p-6 lg:w-[440px] lg:shrink-0 lg:border-r lg:border-b-0 lg:p-8">
          <div className="mb-6 flex flex-col gap-1">
            <h1 className="text-foreground text-[20px] font-semibold tracking-[-0.025em]">
              Schedule one task across all 3 apps
            </h1>
            <p className="text-muted-foreground text-[13px] leading-relaxed">
              Creates a Trello card, books the matching Google Calendar block, and writes a Markdown
              summary to Dropbox in one request.
            </p>
          </div>

          <form onSubmit={(event) => void handleSubmit(event)} className="flex flex-col gap-4">
            <div className="flex flex-col gap-1.5">
              <label htmlFor="wf-title" className="text-foreground text-xs font-medium">
                Task &amp; event title
              </label>
              <input
                id="wf-title"
                type="text"
                required
                maxLength={256}
                value={title}
                onChange={(event) => setTitle(event.target.value)}
                className="border-border bg-surface text-foreground focus:border-primary/50 focus:ring-primary/15 h-9 rounded-lg border px-3 text-[13.5px] focus:ring-2 focus:outline-none"
              />
            </div>

            <div className="flex flex-col gap-1.5">
              <label htmlFor="wf-date" className="text-foreground text-xs font-medium">
                Date ({getBrowserTimeZone()})
              </label>
              <input
                id="wf-date"
                type="date"
                required
                value={date}
                onChange={(event) => setDate(event.target.value)}
                className="border-border bg-surface text-foreground focus:border-primary/50 focus:ring-primary/15 h-9 rounded-lg border px-3 font-mono text-xs tabular-nums focus:ring-2 focus:outline-none"
              />
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div className="flex flex-col gap-1.5">
                <label htmlFor="wf-start" className="text-foreground text-xs font-medium">
                  Start time
                </label>
                <input
                  id="wf-start"
                  type="time"
                  required
                  value={startTime}
                  onChange={(event) => setStartTime(event.target.value)}
                  className="border-border bg-surface text-foreground focus:border-primary/50 focus:ring-primary/15 h-9 rounded-lg border px-3 font-mono text-xs tabular-nums focus:ring-2 focus:outline-none"
                />
              </div>

              <div className="flex flex-col gap-1.5">
                <label htmlFor="wf-end" className="text-foreground text-xs font-medium">
                  End time
                </label>
                <input
                  id="wf-end"
                  type="time"
                  required
                  value={endTime}
                  onChange={(event) => setEndTime(event.target.value)}
                  className="border-border bg-surface text-foreground focus:border-primary/50 focus:ring-primary/15 h-9 rounded-lg border px-3 font-mono text-xs tabular-nums focus:ring-2 focus:outline-none"
                />
              </div>
            </div>

            {requireM2Destinations ? (
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div className="flex flex-col gap-1.5">
                  <label htmlFor="wf-trello-list" className="text-foreground text-xs font-medium">
                    Trello list
                  </label>
                  {trelloConnected && trelloLists.length > 0 ? (
                    <select
                      id="wf-trello-list"
                      value={effectiveTrelloListId}
                      onChange={(event) => setTrelloListId(event.target.value)}
                      className="border-border bg-surface text-foreground focus:border-primary/50 focus:ring-primary/15 h-9 rounded-lg border px-2.5 text-xs focus:ring-2 focus:outline-none"
                    >
                      {trelloLists.map((list) => (
                        <option key={list.id} value={list.id}>
                          {list.label}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <p className="text-muted-foreground text-xs">
                      {!trelloConnected
                        ? "Connect Trello in Connections first."
                        : trelloListsQuery.isPending
                          ? "Loading writable Trello lists..."
                          : trelloListsQuery.isError
                            ? "Could not load Trello lists. Reconnect or retry."
                            : "No writable Trello lists found."}
                    </p>
                  )}
                </div>

                <div className="flex flex-col gap-1.5">
                  <label
                    htmlFor="wf-summary-folder"
                    className="text-foreground text-xs font-medium"
                  >
                    Dropbox folder
                  </label>
                  <input
                    id="wf-summary-folder"
                    type="text"
                    required
                    value={summaryFolder}
                    onChange={(event) => setSummaryFolder(event.target.value)}
                    placeholder="/Apps/Kickoff"
                    className="border-border bg-surface text-foreground focus:border-primary/50 focus:ring-primary/15 h-9 rounded-lg border px-2.5 font-mono text-xs focus:ring-2 focus:outline-none"
                  />
                </div>
              </div>
            ) : null}

            {invalidTimeRange ? (
              <p role="alert" className="text-destructive text-xs font-medium">
                {!startIso || !endIso
                  ? "Choose a valid local date and time."
                  : "End time must be after start time."}
              </p>
            ) : (
              <p className="text-muted-foreground flex items-center gap-1.5 text-xs">
                <Calendar className="text-calendar size-3.5" />
                <span>
                  Duration: <strong className="text-foreground font-medium">{duration}</strong>
                </span>
              </p>
            )}

            <div className="border-border/80 mt-2 flex items-center justify-end border-t pt-4">
              <Button
                type="submit"
                disabled={submitting || !title.trim() || invalidTimeRange || missingM2Destinations}
                size="md"
              >
                <Zap />
                {submitting ? "Scheduling..." : "Schedule across apps"}
              </Button>
            </div>
          </form>
        </section>

        {/* Right pane: Live preview OR Confirmed receipt / Leftovers */}
        <section className="flex-1 overflow-y-auto px-6 py-7 lg:px-10">
          <div className="mx-auto flex max-w-2xl flex-col gap-6">
            {error ? (
              <Alert tone="destructive" title={error.title} description={error.guidance}>
                {error.leftovers && error.leftovers.length > 0 ? (
                  <div className="mt-2 flex flex-col gap-2">
                    <p className="text-foreground text-xs font-semibold">
                      Records to inspect before retrying:
                    </p>
                    <ul className="flex flex-col gap-1.5 text-xs">
                      {error.leftovers.map((item, idx) => (
                        <li
                          key={`${item.kind}-${item.id ?? item.path ?? idx}`}
                          className="flex flex-wrap items-center gap-2"
                        >
                          <Badge tone={item.state === "uncertain" ? "warning" : "neutral"}>
                            {item.state}
                          </Badge>
                          <span className="font-medium capitalize">{item.kind}</span>
                          <code className="bg-surface rounded px-1.5 py-0.5 font-mono text-[11px]">
                            {item.path ?? item.id ?? "unknown"}
                          </code>
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}
              </Alert>
            ) : null}

            {result ? (
              <div className="flex flex-col gap-5">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex items-center gap-2.5">
                    <span className="bg-success-surface text-success flex size-7 items-center justify-center rounded-full">
                      <CheckCircle2 className="size-4" />
                    </span>
                    <h2 className="text-foreground text-base font-semibold">
                      Scheduled in Trello, Calendar, and Dropbox
                    </h2>
                  </div>
                  <Button variant="outline" size="sm" onClick={() => void copyReceiptIds()}>
                    <Copy />
                    Copy IDs
                  </Button>
                </div>

                <div className="border-border divide-border/80 divide-y border-y">
                  <div className="flex items-center justify-between gap-4 py-3">
                    <div className="flex items-center gap-3">
                      <span className="bg-trello size-2 rounded-full" />
                      <div>
                        <p className="text-foreground text-[13.5px] font-medium">
                          {result.issue.title}
                        </p>
                        <p className="text-muted-foreground text-xs">Trello card</p>
                      </div>
                    </div>
                    <code className="text-muted-foreground font-mono text-xs">
                      {result.issue.id}
                    </code>
                  </div>

                  <div className="flex items-center justify-between gap-4 py-3">
                    <div className="flex items-center gap-3">
                      <span className="bg-calendar size-2 rounded-full" />
                      <div>
                        <p className="text-foreground text-[13.5px] font-medium">
                          {result.event.title}
                        </p>
                        <p className="text-muted-foreground font-mono text-xs tabular-nums">
                          {localTimeParts(result.event.start).date}{" "}
                          {localTimeParts(result.event.start).time} -{" "}
                          {localTimeParts(result.event.end).time} {getBrowserTimeZone()}
                        </p>
                      </div>
                    </div>
                    <code className="text-muted-foreground font-mono text-xs">
                      {result.event.id}
                    </code>
                  </div>

                  <div className="flex items-center justify-between gap-4 py-3">
                    <div className="flex items-center gap-3">
                      <span className="bg-dropbox size-2 rounded-full" />
                      <div>
                        <p className="text-foreground text-[13.5px] font-medium">
                          Markdown summary
                        </p>
                        <p className="text-muted-foreground text-xs">Dropbox</p>
                      </div>
                    </div>
                    <code className="text-muted-foreground font-mono text-xs">
                      {result.summary.id}
                    </code>
                  </div>
                </div>

                <pre className="border-border bg-rail text-foreground overflow-x-auto rounded-lg border p-4 font-mono text-xs leading-relaxed">
                  {result.summary.markdown}
                </pre>
              </div>
            ) : (
              <div className="flex flex-col gap-5">
                <div className="flex flex-col gap-1">
                  <p className="text-muted-foreground text-xs font-medium tracking-wide uppercase">
                    Live destination preview
                  </p>
                  <p className="text-foreground text-base font-semibold">
                    {title.trim() || "Untitled task"}
                  </p>
                </div>

                <div className="border-border divide-border/80 divide-y border-y">
                  <div className="flex items-center justify-between gap-4 py-3.5">
                    <div className="flex items-center gap-3">
                      <span className="bg-trello size-2 rounded-full" />
                      <div>
                        <p className="text-foreground text-[13.5px] font-medium">1 Trello card</p>
                        <p className="text-muted-foreground text-xs">{trelloTarget}</p>
                      </div>
                    </div>
                    <Badge tone="neutral">Step 1</Badge>
                  </div>

                  <div className="flex items-center justify-between gap-4 py-3.5">
                    <div className="flex items-center gap-3">
                      <span className="bg-calendar size-2 rounded-full" />
                      <div>
                        <p className="text-foreground text-[13.5px] font-medium">
                          1 Google Calendar event
                        </p>
                        <p className="text-muted-foreground font-mono text-xs tabular-nums">
                          {calendarTarget} · {date} {startTime}-{endTime} {getBrowserTimeZone()}
                        </p>
                      </div>
                    </div>
                    <Badge tone="neutral">Step 2</Badge>
                  </div>

                  <div className="flex items-center justify-between gap-4 py-3.5">
                    <div className="flex items-center gap-3">
                      <span className="bg-dropbox size-2 rounded-full" />
                      <div>
                        <p className="text-foreground text-[13.5px] font-medium">
                          1 Dropbox Markdown summary
                        </p>
                        <p className="text-muted-foreground font-mono text-xs">{dropboxTarget}</p>
                      </div>
                    </div>
                    <Badge tone="neutral">Step 3</Badge>
                  </div>
                </div>

                <p className="text-muted-foreground text-xs leading-relaxed">
                  If a later step fails, Kickoff rolls back earlier steps when safe and reports any
                  remaining or uncertain records instead of silently duplicating items.
                </p>
              </div>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
