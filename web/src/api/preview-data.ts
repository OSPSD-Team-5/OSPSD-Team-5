import type { DraftPlan, PublishOutcome, SessionState, WhatsLeftResponse } from "@/api/types";
import { computePlanRevision } from "@/lib/plan-revision";
import {
  localTimeToIso,
  calendarDayKey,
  addCalendarDays,
  getBrowserTimeZone,
  todayCalendarDay,
} from "@/lib/utils";

export const SAMPLE_HANDOUT = `CS-UY 3943 — HW3 Milestone 2: Build and Ship Kickoff
Due: Wednesday, December 2, 2026 before class.

Deliverables:
1. Define the product brief and extend DESIGN.md with threat model before coding.
2. Build the web interface with a generated OpenAPI client and CI drift check.
3. Implement the separate agent service with bounded tools, revision-bound approvals, and 5 real-model eval runs per scenario.
4. Add Google sign-in, revocable sessions, and per-user connections for Google Calendar, Trello, and Dropbox.
5. Run load checks, game day failure recovery, and DB backup restore rehearsal before publishing the GitHub Release.`;

export const SAMPLE_MEMBERS = "Ka Pui, Niriti, Jim, Juno, Kristie";

export const PREVIEW_SESSION: SessionState = {
  authenticated: true,
  user: {
    id: "usr_demo_team5",
    displayName: "Ka Pui Cheung",
    email: "kapui@nyu.edu",
  },
  csrfToken: "preview-csrf-token",
  connections: [
    {
      provider: "calendar",
      status: "connected",
      accountLabel: "kapui@nyu.edu",
      targetLabel: "Primary calendar",
    },
    {
      provider: "trello",
      status: "connected",
      accountLabel: "@kapui_team5",
      targetLabel: "Kickoff / To Do",
    },
    {
      provider: "dropbox",
      status: "connected",
      accountLabel: "kapui@nyu.edu",
      targetLabel: "/Apps/Kickoff",
    },
  ],
};

/** Generates a realistic editable plan locally when Preview mode is explicitly enabled. */
export function buildPreviewDraft(handout: string, members: string[]): DraftPlan {
  const firstLine = handout
    .split("\n")
    .map((line) => line.trim())
    .find(Boolean);
  const title = firstLine ? firstLine.slice(0, 80) : "Group Assignment Plan";
  const pickMember = (idx: number) => members[idx % Math.max(members.length, 1)] ?? "Unassigned";

  return {
    runId: "run_preview_01",
    assignmentTitle: title,
    dropboxPath: "/Apps/Kickoff/hw3-milestone-2-plan.md",
    tasks: [
      {
        id: "task-1",
        title: "Finalize Product Brief and DESIGN.md threat model",
        owner: pickMember(0),
        dueDate: "2026-11-29",
      },
      {
        id: "task-2",
        title: "Wire per-user Calendar, Trello, and Dropbox connections",
        owner: pickMember(1),
        dueDate: "2026-11-30",
      },
      {
        id: "task-3",
        title: "Run 5x agent evaluations and adversarial checks",
        owner: pickMember(2),
        dueDate: "2026-12-01",
      },
    ],
    events: [
      {
        id: "event-1",
        title: "Kickoff thin-slice integration check-in",
        start: "2026-11-29T20:00:00Z",
        end: "2026-11-29T20:45:00Z",
      },
      {
        id: "event-2",
        title: "Milestone 2 game day & release freeze",
        start: "2026-12-01T19:00:00Z",
        end: "2026-12-01T20:00:00Z",
      },
    ],
  };
}

export function buildPreviewPublishOutcome(plan: DraftPlan): PublishOutcome {
  const revision = computePlanRevision(plan);
  const items = [
    ...plan.tasks.map((task, idx) => ({
      id: `res-task-${idx + 1}`,
      provider: "trello" as const,
      title: `${task.title} (${task.owner})`,
      externalId: `6749a000000000000000000${idx + 1}`,
      url: `https://trello.com/c/demo${idx + 1}`,
      status: "created" as const,
    })),
    ...plan.events.map((event, idx) => ({
      id: `res-event-${idx + 1}`,
      provider: "calendar" as const,
      title: event.title,
      externalId: `evt_kickoff_${idx + 1}`,
      url: `https://calendar.google.com/calendar/event?eid=demo${idx + 1}`,
      status: "created" as const,
    })),
    {
      id: "res-summary",
      provider: "dropbox" as const,
      title: plan.dropboxPath,
      externalId: plan.dropboxPath,
      url: "https://www.dropbox.com/home/Apps/Kickoff",
      status: "created" as const,
    },
  ];

  const summaryMarkdown = [
    `# ${plan.assignmentTitle}`,
    "",
    `Approved revision: \`${revision}\``,
    "",
    "## Tasks",
    ...plan.tasks.map((task) => `- ${task.title} — ${task.owner} (due ${task.dueDate})`),
    "",
    "## Milestones",
    ...plan.events.map((event) => `- ${event.title} (${event.start} to ${event.end})`),
  ].join("\n");

  return {
    revision,
    status: "succeeded",
    items,
    leftovers: [],
    summaryMarkdown,
  };
}

export function buildPreviewWhatsLeft(
  cutoffDate: string,
  question: string,
  today: string = todayCalendarDay(getBrowserTimeZone()),
): WhatsLeftResponse {
  const dayOne = addCalendarDays(today, 1);
  const dayTwo = addCalendarDays(today, 2);
  const dayThree = addCalendarDays(today, 3);
  const allItems = [
    {
      id: "wl-1",
      provider: "trello" as const,
      title: "Wire per-user Trello credentials and OAuth 1.0a connect",
      dueAt: localTimeToIso(dayOne, "23:59"),
      owner: "Jim",
      url: "https://trello.com/c/demo2",
    },
    {
      id: "wl-2",
      provider: "calendar" as const,
      title: "Milestone 2 game day & release freeze",
      dueAt: localTimeToIso(dayTwo, "19:00"),
      owner: "Team 5",
      url: "https://calendar.google.com/calendar/event?eid=demo2",
    },
    {
      id: "wl-3",
      provider: "trello" as const,
      title: "Run 5x agent evaluations and adversarial checks",
      dueAt: localTimeToIso(dayThree, "23:59"),
      owner: "Juno",
      url: "https://trello.com/c/demo3",
    },
  ];

  const cutoffMs = Date.parse(cutoffDate);
  const items = Number.isNaN(cutoffMs)
    ? allItems
    : allItems.filter((item) => calendarDayKey(item.dueAt, getBrowserTimeZone()) <= cutoffDate);

  const summary =
    items.length === 0
      ? `Nothing is due on or before ${cutoffDate}.`
      : `${items.length} item${items.length === 1 ? "" : "s"} due on or before ${cutoffDate} across Trello and Google Calendar.`;

  return {
    cutoffDate,
    question,
    summary,
    items,
    unconfirmed: [],
    missingProviders: [],
    unavailableProviders: [],
  };
}
