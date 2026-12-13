import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { ArrowUpRight, Calendar, CheckCircle2, Search } from "lucide-react";
import { useState, type FormEvent } from "react";

import { KickoffApiError, queryWhatsLeft } from "@/api/client";
import { buildPreviewWhatsLeft } from "@/api/preview-data";
import type { WhatsLeftItem } from "@/api/types";
import { useAppContext } from "@/components/app-context";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { mapApiError } from "@/lib/errors";
import {
  addCalendarDays,
  avatarToneClass,
  calendarDayKey,
  cn,
  formatDateTime,
  formatDayHeading,
  formatShortCutoffLabel,
  getBrowserTimeZone,
  getInitials,
  safeExternalUrl,
  todayCalendarDay,
} from "@/lib/utils";
import { ProgressChatScreen } from "@/screens/progress-chat-screen";

interface QuickCutoffPreset {
  label: string;
  questionTarget: string;
  date: string;
}

function buildQuickCutoffs(
  today: string,
): readonly [QuickCutoffPreset, QuickCutoffPreset, QuickCutoffPreset] {
  const tomorrow = addCalendarDays(today, 1);
  const inThreeDays = addCalendarDays(today, 3);
  const inSevenDays = addCalendarDays(today, 7);
  const threeDaysLabel = formatShortCutoffLabel(inThreeDays);
  const sevenDaysLabel = formatShortCutoffLabel(inSevenDays);
  return [
    { label: "Tomorrow", questionTarget: "tomorrow", date: tomorrow },
    { label: threeDaysLabel, questionTarget: threeDaysLabel, date: inThreeDays },
    { label: sevenDaysLabel, questionTarget: sevenDaysLabel, date: inSevenDays },
  ];
}

function groupByDay(items: WhatsLeftItem[], timeZone: string): Array<[string, WhatsLeftItem[]]> {
  const buckets = new Map<string, WhatsLeftItem[]>();
  for (const item of items) {
    const dayKey = calendarDayKey(item.dueAt, timeZone);
    const list = buckets.get(dayKey) ?? [];
    list.push(item);
    buckets.set(dayKey, list);
  }
  return Array.from(buckets.entries()).sort(([a], [b]) => a.localeCompare(b));
}

export function WhatsLeftScreen() {
  const { previewMode, session } = useAppContext();
  const [chatOpen, setChatOpen] = useState(false);

  const timezone = getBrowserTimeZone();
  const today = todayCalendarDay(timezone);
  const quickCutoffs = buildQuickCutoffs(today);
  const defaultPreset = quickCutoffs[2];
  const defaultQuestion = `What's left before ${defaultPreset.questionTarget}?`;

  const [cutoffInput, setCutoffInput] = useState(defaultPreset.date);
  const [questionInput, setQuestionInput] = useState(defaultQuestion);
  const [submitted, setSubmitted] = useState({
    cutoffDate: defaultPreset.date,
    question: defaultQuestion,
  });

  const query = useQuery({
    queryKey: [
      "kickoff",
      "whats-left",
      previewMode,
      today,
      submitted.cutoffDate,
      submitted.question,
      timezone,
    ],
    queryFn: async () => {
      if (previewMode) {
        return buildPreviewWhatsLeft(submitted.cutoffDate, submitted.question, today);
      }
      return queryWhatsLeft({ ...submitted, timezone });
    },
    enabled: !chatOpen || previewMode,
    retry: false,
  });

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    const nextCutoff = cutoffInput.trim() || defaultPreset.date;
    const nextQuestion = questionInput.trim() || `What's left before ${nextCutoff}?`;
    if (nextCutoff === submitted.cutoffDate && nextQuestion === submitted.question) {
      void query.refetch();
      return;
    }
    setSubmitted({ cutoffDate: nextCutoff, question: nextQuestion });
  }

  function applyQuickCutoff(preset: QuickCutoffPreset) {
    const nextQuestion = `What's left before ${preset.questionTarget}?`;
    setCutoffInput(preset.date);
    setQuestionInput(nextQuestion);
    setSubmitted({ cutoffDate: preset.date, question: nextQuestion });
  }

  const uiError =
    query.error instanceof KickoffApiError
      ? query.error.uiError
      : query.error
        ? mapApiError({ code: "unknown" })
        : null;

  const grouped = query.data ? groupByDay(query.data.items, timezone) : [];
  const hasIncompleteSources = Boolean(
    query.data &&
    (query.data.unconfirmed.length > 0 ||
      query.data.missingProviders.length > 0 ||
      query.data.unavailableProviders.length > 0),
  );

  if (chatOpen && !previewMode) {
    return (
      <ProgressChatScreen
        key={
          session.authenticated
            ? `${session.user?.id ?? ""}:${session.csrfToken ?? ""}`
            : "signed-out"
        }
        onClose={() => setChatOpen(false)}
      />
    );
  }

  return (
    <div className="flex flex-1 flex-col">
      {/* Top contextual header */}
      <div className="border-border/80 flex min-h-13 flex-wrap items-center justify-between gap-2 border-b px-6 py-2 lg:px-8">
        <div className="flex items-center gap-2">
          <span className="text-foreground text-[13px] font-semibold">Upcoming</span>
          <span className="text-muted-foreground text-xs">Read-only • Trello & Calendar</span>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {!previewMode ? (
            <Button variant="outline" size="sm" onClick={() => setChatOpen(true)}>
              Ask Agent
            </Button>
          ) : null}
          {quickCutoffs.map((preset) => {
            const active = submitted.cutoffDate === preset.date;
            return (
              <button
                key={preset.date}
                type="button"
                aria-pressed={active}
                onClick={() => applyQuickCutoff(preset)}
                className={cn(
                  "cursor-pointer rounded-md px-2.5 py-1 text-xs font-medium transition-colors",
                  active
                    ? "bg-primary-surface text-primary"
                    : "text-muted-foreground hover:bg-surface-subtle hover:text-foreground",
                )}
              >
                {preset.label}
              </button>
            );
          })}
        </div>
      </div>

      <div className="flex-1 overflow-y-auto px-6 py-7 lg:px-8">
        <div className="mx-auto flex max-w-4xl flex-col gap-7">
          <div className="flex flex-col gap-1">
            <h1 className="text-foreground text-[22px] font-semibold tracking-[-0.025em]">
              What&apos;s left before a deadline
            </h1>
            <p className="text-muted-foreground text-[13.5px]">
              Checks your connected Trello board and Google Calendar without making any changes.
            </p>
          </div>

          {/* Single inline query bar */}
          <form
            onSubmit={handleSubmit}
            className="border-border bg-rail/60 flex flex-col gap-3 rounded-xl border p-3 sm:flex-row sm:items-end"
          >
            <div className="flex min-w-0 flex-1 flex-col gap-1">
              <label
                htmlFor="whats-left-question"
                className="text-muted-foreground text-[11px] font-medium tracking-wide uppercase"
              >
                Question
              </label>
              <div className="relative flex items-center">
                <Search className="text-muted-foreground pointer-events-none absolute left-2.5 size-3.5" />
                <input
                  id="whats-left-question"
                  type="text"
                  maxLength={500}
                  value={questionInput}
                  onChange={(event) => setQuestionInput(event.target.value)}
                  className="border-border bg-surface text-foreground focus:border-primary/50 focus:ring-primary/15 h-9 w-full rounded-lg border pr-3 pl-8 text-[13px] focus:ring-2 focus:outline-none"
                />
              </div>
            </div>

            <div className="flex flex-col gap-1 sm:w-44">
              <label
                htmlFor="whats-left-cutoff"
                className="text-muted-foreground text-[11px] font-medium tracking-wide uppercase"
              >
                Due by
              </label>
              <input
                id="whats-left-cutoff"
                type="date"
                value={cutoffInput}
                onChange={(event) => setCutoffInput(event.target.value)}
                className="border-border bg-surface text-foreground focus:border-primary/50 focus:ring-primary/15 h-9 w-full rounded-lg border px-2.5 font-mono text-xs tabular-nums focus:ring-2 focus:outline-none"
              />
            </div>

            <Button type="submit" size="md" disabled={query.isFetching} className="h-9">
              {query.isFetching ? "Checking..." : "Check"}
            </Button>
          </form>

          {uiError ? (
            <Alert
              tone="destructive"
              title={uiError.title}
              description={uiError.guidance}
              action={
                uiError.code === "unauthorized" ? (
                  <Link
                    to="/connections"
                    className="text-foreground hover:text-primary text-xs font-medium underline underline-offset-2"
                  >
                    Sign in
                  </Link>
                ) : (
                  <Button variant="outline" size="sm" onClick={() => void query.refetch()}>
                    Retry
                  </Button>
                )
              }
            />
          ) : null}

          {query.data?.missingProviders.length ? (
            <Alert
              tone="warning"
              title="Some sources need reconnecting"
              description={`Reconnect ${query.data.missingProviders
                .map((p) => (p === "trello" ? "Trello" : "Google Calendar"))
                .join(" and ")} to include those items.`}
              action={
                <Link
                  to="/connections"
                  className="text-foreground hover:text-primary text-xs font-medium underline underline-offset-2"
                >
                  Open apps
                </Link>
              }
            />
          ) : null}

          {query.data?.unavailableProviders.length ? (
            <Alert
              tone="warning"
              title="Temporary provider issue"
              description={`${query.data.unavailableProviders
                .map((p) => (p === "trello" ? "Trello" : "Google Calendar"))
                .join(" and ")} could not be read right now. Try again shortly.`}
              action={
                <Button variant="outline" size="sm" onClick={() => void query.refetch()}>
                  Retry
                </Button>
              }
            />
          ) : null}

          {query.isPending ? (
            <div className="border-border divide-border/75 divide-y border-y">
              {[0, 1, 2].map((row) => (
                <div key={row} className="flex items-center justify-between py-3.5">
                  <div className="bg-muted h-4 w-72 animate-pulse rounded" />
                  <div className="bg-muted h-4 w-24 animate-pulse rounded" />
                </div>
              ))}
            </div>
          ) : query.data ? (
            <div className="flex flex-col gap-6">
              <div className="border-border flex flex-wrap items-center justify-between gap-2 border-b pb-3">
                <p className="text-foreground text-sm font-medium">{query.data.summary}</p>
                <span className="text-muted-foreground font-mono text-xs tabular-nums">
                  Cutoff {query.data.cutoffDate}
                </span>
              </div>

              {grouped.length === 0 ? (
                hasIncompleteSources ? (
                  query.data.unconfirmed.length === 0 ? (
                    <div className="flex flex-col items-center gap-2 py-10 text-center">
                      <p className="text-foreground text-sm font-semibold">
                        No confirmed items loaded
                      </p>
                      <p className="text-muted-foreground max-w-sm text-xs">
                        Some connected sources were skipped or unavailable. Reconnect or retry above
                        for a complete picture through{" "}
                        <span className="font-mono">{query.data.cutoffDate}</span>.
                      </p>
                    </div>
                  ) : null
                ) : (
                  <div className="flex flex-col items-center gap-2 py-12 text-center">
                    <span className="bg-primary-surface text-primary flex size-9 items-center justify-center rounded-full">
                      <CheckCircle2 className="size-4.5" />
                    </span>
                    <p className="text-foreground text-sm font-semibold">
                      Nothing left from your Kickoff plans
                    </p>
                    <p className="text-muted-foreground max-w-sm text-xs">
                      No open cards or milestones published with Kickoff are due on or before{" "}
                      <span className="font-mono">{query.data.cutoffDate}</span>.
                    </p>
                  </div>
                )
              ) : (
                <div className="flex flex-col gap-6">
                  {grouped.map(([day, items]) => (
                    <section key={day} className="flex flex-col">
                      <div className="border-border flex items-center justify-between border-b pb-2">
                        <h2 className="text-foreground flex items-center gap-2 text-xs font-semibold tracking-wide uppercase">
                          <Calendar className="text-muted-foreground size-3.5" />
                          <span>{formatDayHeading(day)}</span>
                        </h2>
                        <span className="text-muted-foreground font-mono text-[11px] tabular-nums">
                          {items.length} item{items.length === 1 ? "" : "s"}
                        </span>
                      </div>

                      <div className="divide-border/75 divide-y">
                        {items.map((item) => {
                          const safe = safeExternalUrl(item.url);
                          const isTrello = item.provider === "trello";
                          return (
                            <div
                              key={item.id}
                              className="flex flex-wrap items-center justify-between gap-3 py-3"
                            >
                              <div className="flex min-w-0 flex-1 items-center gap-3">
                                <span
                                  className={cn(
                                    "size-2 shrink-0 rounded-full",
                                    isTrello ? "bg-trello" : "bg-calendar",
                                  )}
                                />
                                <div className="min-w-0">
                                  <p className="text-foreground truncate text-[13.5px] font-medium">
                                    {item.title}
                                  </p>
                                  <p className="text-muted-foreground mt-0.5 flex flex-wrap items-center gap-2 text-xs">
                                    <span>{isTrello ? "Trello card" : "Calendar event"}</span>
                                    {item.assignmentTitle ? (
                                      <>
                                        <span>•</span>
                                        <span className="truncate">{item.assignmentTitle}</span>
                                      </>
                                    ) : null}
                                    <span>•</span>
                                    <span className="font-mono text-[11px] tabular-nums">
                                      {formatDateTime(item.dueAt)}
                                    </span>
                                  </p>
                                </div>
                              </div>

                              <div className="flex shrink-0 items-center gap-3">
                                {item.owner ? (
                                  <span className="inline-flex items-center gap-1.5 text-xs">
                                    <span
                                      className={cn(
                                        "flex size-5 items-center justify-center rounded-full text-[9.5px] font-semibold",
                                        avatarToneClass(item.owner),
                                      )}
                                    >
                                      {getInitials(item.owner)}
                                    </span>
                                    <span className="text-muted-foreground hidden sm:inline">
                                      {item.owner}
                                    </span>
                                  </span>
                                ) : null}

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
                    </section>
                  ))}
                </div>
              )}

              {query.data.unconfirmed.length > 0 ? (
                <section aria-label="Unconfirmed tasks" className="flex flex-col gap-2">
                  <div className="border-border flex items-center justify-between border-b pb-2">
                    <h2 className="text-warning text-xs font-semibold tracking-wide uppercase">
                      Could not verify in Trello ({query.data.unconfirmed.length})
                    </h2>
                    <span className="text-muted-foreground text-[11px]">
                      Moved to another list or unreadable in Trello
                    </span>
                  </div>
                  <div className="divide-border/75 divide-y">
                    {query.data.unconfirmed.map((item) => {
                      const safe = safeExternalUrl(item.url);
                      return (
                        <div
                          key={`unconfirmed-${item.id}`}
                          className="flex flex-wrap items-center justify-between gap-3 py-2.5"
                        >
                          <div className="min-w-0 flex-1">
                            <p className="text-foreground truncate text-[13px] font-medium">
                              {item.title}
                            </p>
                            <p className="text-muted-foreground mt-0.5 flex flex-wrap items-center gap-2 text-xs">
                              {item.assignmentTitle ? (
                                <>
                                  <span className="truncate">{item.assignmentTitle}</span>
                                  <span>•</span>
                                </>
                              ) : null}
                              <span className="font-mono text-[11px] tabular-nums">
                                {formatDateTime(item.dueAt)}
                              </span>
                            </p>
                          </div>
                          {safe ? (
                            <a
                              href={safe}
                              target="_blank"
                              rel="noreferrer noopener"
                              className="text-primary hover:text-foreground inline-flex items-center gap-1 text-xs font-medium"
                            >
                              Check card
                              <ArrowUpRight className="size-3.5" />
                            </a>
                          ) : null}
                        </div>
                      );
                    })}
                  </div>
                </section>
              ) : null}
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}
