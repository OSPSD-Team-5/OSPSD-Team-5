# Kickoff — Product Brief (HW3 Milestone 2)

| Field | Value |
| --- | --- |
| Product | **Kickoff** (group assignment planner across Trello, Google Calendar, and Dropbox) |
| Team | OSPSD Team 5 (Ka Pui Cheung, Niriti Pahadi, Yu-Chun (Jim) Lo, Juno Lee, Kristie Lee) |
| Status | **Draft for Milestone 2 team review (2026-11-28)** |
| Format | **Project Spec / One-Pager (Linear style)** — chosen so the problem, scoped scenarios, success metrics, assumptions, and linked engineering tracker stay compact and aligned with PRs over a five-day build. |
| Architecture | [DESIGN.md](../DESIGN.md) |
| Issue tracker | [GitHub Issues](https://github.com/OSPSD-Team-5/OSPSD-Team-5/issues) (Milestone 2 board maintained by Track 5) |

## Problem

When a college course posts a multi-week group assignment handout, teams lose their first day to manual coordination overhead. One student reads a ten-page prompt, copies subtasks into Trello, forgets to schedule check-ins on Google Calendar, and drops the handout and notes in a chat thread where nobody can find them a week later. Because tasks, deadlines, and source files start out of sync, teammates miss intermediate milestones and spend meeting time asking "what is still due before Tuesday?" instead of building.

## Target User and Non-Users

- **Who Kickoff is for:** College students coordinating 3 to 6 person multi-week course projects who already split deliverables across an issue tracker, a shared calendar, and cloud files.
- **Who Kickoff is not for:** Enterprise engineering teams managing multi-sprint Jira backlogs, solo students tracking homework on a personal checklist, or users who want an autonomous bot to modify calendars and boards without reviewing changes first.

## Evidence and Discovery Notes

**Is this only Team 5's problem, or do other people have it?** It is shared across project-based CS courses, not unique to Team 5.

- **Observed within Team 5 (HW1–HW3):** During HW2 and HW3 Milestone 1, splitting multi-level handouts across five schedules required manually translating handout sections into GitHub issues, shared deadlines, and design docs; unclear handoffs between sub-tasks caused late integration surprises.
- **External student discovery (optional L1 check — in progress):** Three teammates are conducting short 10-minute interviews with students outside Team 5 (quotes and observation notes to be linked in `docs/DISCOVERY_NOTES.md` before submission). Until those notes are committed, external frequency claims remain assumptions to validate rather than confirmed interview evidence.

## Key Scenarios

### Scenario 1: Handout to Approved Team Plan (All Three Verticals)

1. A student signs in to Kickoff with Google and connects their own Google Calendar, Trello, and Dropbox accounts (separate from sign-in; each connection shows its status and destination).
2. The student pastes or uploads a group assignment handout, enters teammate names, and asks Kickoff to draft a team plan (or runs the Level 2 fixed workflow directly to schedule and document a single task).
3. Kickoff's agent extracts concrete tasks (title, owner, due date), calendar milestones/check-ins (title, start, end), and a Markdown summary path in Dropbox, then returns one reviewable plan revision.
4. The student edits titles, owners, dates, or destinations in the web UI. Any edit creates a new plan revision and invalidates prior approval.
5. The student explicitly approves the exact plan revision and clicks **Approve and Publish**.
6. The API verifies the session, approval revision, and all three provider connections before writing, then creates Trello cards, schedules Google Calendar events, saves the approved Markdown plan to Dropbox, and verifies results.
7. The web UI displays each created item with direct provider links. If a provider fails mid-publish, Kickoff reports the failed step, which earlier items succeeded or were rolled back, and any `leftovers` that require manual reconciliation.

### Scenario 2: "What's Left Before [Date]?" (Read-Only Cross-Vertical)

1. A signed-in student opens **What's left** and asks what is still due before a target date (for example, "What's left before Tuesday?").
2. Because this operation only reads data, the agent runs without a write-approval gate, queries the student's connected Trello list and Google Calendar through the API service, and summarizes open tasks and upcoming milestones due before the cutoff.
3. The web UI renders the summary grouped by deadline with validated `https://` links back to the source records and clearly distinguishes empty results from disconnected providers.

## Scope (v1 for Milestone 2)

| Priority | Capability | Rationale |
| --- | --- | --- |
| **Must** | Google OIDC sign-in, server-managed `HttpOnly` sessions, CSRF protection, and sign-out / revoke-all sessions | Required for Level 4.1 user isolation across real launch-week users. |
| **Must** | Per-user encrypted connections for Google Calendar, Trello, and Dropbox with status, destination label, disconnect, and reconnect | Prevents fallback to the shared M1 test account and preserves HW2 shared-contract packages. |
| **Must** | Web interface (`web/`) with OpenAPI-generated TypeScript client and CI drift check, covering Level 2 fixed workflow and Level 3 scenarios | Satisfies Level 2 client boundary and keeps API/UI contracts synchronized automatically. |
| **Must** | Separate Agent Service with bounded tool loop, scripted fake model for CI, revision-bound approval policy, and prompt-injection containment | Satisfies Level 3 and Level 4.2 agent execution and safety boundaries. |
| **Must** | Scenario 1 (Handout → Editable Plan → Approved Publish across all 3 verticals) and Scenario 2 ("What's left before [date]?") | Two focused scenarios, with Scenario 1 exercising all three verticals end-to-end. |
| **Must** | Level 5 readiness: capacity estimates, load/failure checks, kill switch, observability dashboard + tested alert, runbook, game day, DB restore drill | Ensures safe operation during Launch Week (Dec 2–6). |
| **Should** | Upload `.txt`/`.md` handout files in addition to pasting text, and one-click copy for published links and IDs | Cuts copy-paste friction for launch-week testers without adding backend complexity. |
| **Won't** | **"Move my tasks, I have a midterm"** (cross-service rescheduling) | Rescheduling requires conflict checks and update/delete coordination across Trello and Calendar plus a second approval loop; deferring keeps v1 reliable within five days. |
| **Won't** | **Multiplayer shared sessions** (several students editing one live plan) | Requires per-approver credential attribution across multiple accounts; one coordinator publishing for the group covers the core job for v1. |
| **Won't** | **CLI, desktop app, or Slack bot** | A responsive web app serves both desktop and phone browsers without splitting effort across multiple clients. |
| **Won't** | **Automatic retries on uncertain provider writes** | Preserves our M1 safety rule: uncertain writes are surfaced in `leftovers` for reconciliation rather than risking duplicate cards or events. |

## Success Metrics and Guardrails

Measured during Launch Week (December 2–6, 2026) and pre-launch evaluations:

- **Scenario 1 completion:** At least 80% of valid handout runs end in a user-approved, provider-verified publish across Trello, Google Calendar, and Dropbox.
- **Scenario 1 speed:** p95 time to draft a reviewable plan is ≤45 seconds (measured separately from human review time); p95 ordinary API requests ≤300 ms.
- **Scenario 2 accuracy:** At least 90% of "What's left before [date]?" answers accurately match live open Trello cards and Calendar events with zero invented items.
- **Non-negotiable guardrails:**
  - **0** cross-user data leaks or unauthorized provider calls (verified by User A / User B automated tests).
  - **0** provider writes without an explicit approval matching the exact plan revision hash.
  - **0** provider tokens, session secrets, or raw internal stack traces in UI payloads, logs, or model context.

## Assumptions and Risks (Ranked by Damage)

| Rank | Assumption / Risk | Impact if Wrong | Verification / Mitigation | Status |
| --- | --- | --- | --- | --- |
| 1 | **Per-user credentials work cleanly through all three HW2 packages** (Team 5 Calendar, Team 4 Trello, Team 3/1 Dropbox) | Blocks Level 4.1 multi-user isolation or breaks contract-swapping requirement. | Dropbox already constructs a per-request SDK client (`app/storage_package.py`). `team5-calendar` v0.2.0 (`782b1d3`) adds in-memory credentials and `list_upcoming`. Track 2 pins Team 4's `v1.1.0` with explicit `api_key`, `token`, and user-selected `list_id`. | Verified (`team5-calendar` v0.2.0 released; Team 4 `v1.1.0` pin in Track 2) |
| 2 | **LLM reliably extracts structured tasks and valid ISO dates from real course handouts** | Broken plans erode user trust and fail the 5x evaluation target. | Run Track 5 / Track 4 assumption script across 3 real assignment handouts, validate strictly with Pydantic before showing the draft, and allow full editing in the UI before approval. | Planned (Track 4/5 assumption test) |
| 3 | **Session cookies work reliably between the Web UI and API in production** | `*.run.app` is on the Public Suffix List, so separate Cloud Run URLs are cross-site and break `SameSite=Lax` cookies. | Agreed single public HTTPS origin (`/` -> `web/dist` with SPA fallback, `/api/*` -> API, `/agent/*` -> Agent) with `SameSite=Lax; Secure; HttpOnly; Path=/` cookie. | Decided (PR #66 merged) |
| 4 | **Partial failure across three providers leaves a confusing or duplicated state** | Duplicate Trello cards or orphaned Calendar events during launch week. | Pre-check all required connections before the first write; preserve M1's never-retry-uncertain-writes policy and surface `step` + `leftovers` directly in the publish view. | Carried from M1; extended in Track 2 |

## Open Questions

| Question | Owner | Status |
| --- | --- | --- |
| Browser -> API vs. Agent routing and session validation? | Juno, Jim, Kristie | **Decided (#66):** single origin; browser starts runs at `/api/runs`, sends chat/progress/cancel to `/agent/*`, and API issues short-lived backend run tokens. |
| How is each student's destination Trello `list_id` selected? | Jim & Niriti | **Decided (#66):** Track 2 lists writable lists via Team 4 `v1.1.0`, validates and stores the chosen list ID + `target_label` in the plan revision. |
| Which single origin and Postgres database host M2? | Kristie | **Decided:** one public HTTPS origin (`/`, `/api/*`, `/agent/*`) + managed Neon Postgres (`kickoff`, pooled runtime + direct migration roles). |
| Which LLM provider and model quota gives enough headroom for 5x evals + Launch Week? | Juno & Kristie | Open (Track 4/5) |
| Have course staff email addresses been added to Google OAuth / Dropbox test-user allowlists? | Jim | Target 2026-11-30 |
