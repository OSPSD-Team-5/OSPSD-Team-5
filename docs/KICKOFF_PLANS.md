# Kickoff plans, approval and publishing (Track 2)

Track 2 stores each plan revision, records the browser's approval of the exact
revision it showed, and publishes an approved plan once with the signed-in
user's own Trello, Calendar and Dropbox connections. It follows the handoff in
[DESIGN.md](../DESIGN.md#handoff-from-the-agent-to-the-api) and uses Track 3's
sessions, run tokens and `get_connection` ([KICKOFF_AUTH.md](KICKOFF_AUTH.md)).

## Which service receives each route

The API serves every route below at its full, unchanged path. Hosting forwards
`/api/*` to the API. The browser never calls `/api/internal/*`; the Agent calls
those routes over its authenticated backend connection.

| Caller | Route | Auth | Result |
| --- | --- | --- | --- |
| Browser | `GET /api/plans` | session | `PlanList`: the user's saved plans, newest first |
| Browser | `GET /api/plans/{plan_id}` | session | `PlanView`: current revision, `digest`, destinations, approval and execution status. Poll this for publish progress |
| Browser | `POST /api/plans/{plan_id}/revisions` | session + CSRF | `201 PlanView`. Body `{base_revision, plan}`. Creates a new revision that needs fresh approval |
| Browser | `POST /api/plans/{plan_id}/approval` | session + CSRF | `PlanView`. Body `{revision, digest}` from the `PlanView` on screen |
| Browser | `GET /api/destinations/trello/lists` | session | `TrelloLists`: `{id, label}` for open lists where the user can add cards |
| Browser | `POST /api/workflows/scheduled-issues` | session + CSRF | Quick schedule. M1 body plus `trello_list_id` and `summary_folder`; M1 `ScheduledIssue` response |
| Browser | `GET /api/progress/whats-left?cutoff_date=YYYY-MM-DD` | session | `WhatsLeft`. Optional `question` (echoed) and `timezone` (IANA, default `UTC`) |
| Agent | `POST /api/internal/runs/{run_id}/plans` | `chat` run token | `201 PlanView`. Body `{plan}` |
| Agent | `POST /api/internal/runs/{run_id}/plans/{plan_id}/revisions` | `chat` run token | `201 PlanView`. Body `{base_revision, plan}` |
| Agent | `GET /api/internal/runs/{run_id}/plans/{plan_id}` | `progress` run token | `PlanView` |
| Agent | `POST /api/internal/runs/{run_id}/plans/{plan_id}/publish` | `publish` run token | `PlanExecution`. Body `{revision}` |
| Agent | `GET /api/internal/runs/{run_id}/progress/whats-left` | `progress` run token | `WhatsLeft`, same parameters as the browser route |

The Agent obtains each run token from
`POST /api/internal/runs/{run_id}/authorize/{operation}` as described in
KICKOFF_AUTH.md. All responses carry `Cache-Control: private, no-store`.

## Plan content

```json
{
  "assignment_title": "HW4 Kickoff",
  "tasks": [{"id": "t1", "title": "Write the design", "owner": "Niriti", "due_date": "2026-12-02"}],
  "events": [{"id": "e1", "title": "Team sync", "start": "2026-12-03T15:00:00Z", "end": "2026-12-03T16:00:00Z"}],
  "trello_list_id": "<24-hex Trello list ID, or null until chosen>",
  "summary_folder": "/Kickoff/HW4"
}
```

- Each task becomes one Trello card. The issue-tracker contract only has a title,
  so the owner and due date go in the title: `[Due 12/2 - Niriti] Write the design`.
  The plan and the Dropbox summary also keep them as separate fields.
- Each event is created on the user's primary Google Calendar. Times use the
  shared Calendar validation.
- One Markdown summary, `kickoff-plan-{plan_id}.md`, is saved in `summary_folder`
  in the user's Dropbox. It lists each card and event ID.
- At most 50 tasks and 50 events. IDs are unique within a plan.

When a revision is saved, the API resolves the Trello list with the user's own
grant and stores its label (`Board / List`). It rejects a list the user can't
write to with `422`. If Trello is not connected yet, it saves the revision with
`label: null`. Approval is refused until every destination is resolved.

## Approval and publishing

1. The Agent drafts with `POST …/plans` and revises with `…/revisions`.
   The browser can also edit. Each edit names `base_revision`, so a stale edit
   returns `409` instead of overwriting newer work.
2. The browser shows the `PlanView` and approves it with
   `{revision, digest}`. A digest that no longer matches returns `409`.
   A run token cannot approve.
3. After approval, the UI asks the Agent to publish in a new request. The Agent
   calls `…/publish` with the approved revision. The API:
   - returns the recorded `PlanExecution` if this plan was already claimed
     (a repeated request never writes twice);
   - otherwise requires the current revision to be approved;
   - checks every required connection and that the approved Trello list is still
     writable, before any write;
   - claims execution atomically, then creates cards, then events, then the summary.
   Before each write it rechecks the initiating session and loads the connection again.
4. Progress is saved after every write. `GET /api/plans/{plan_id}` returns
   `execution.status` (`running`, `succeeded` or `failed`), per-item status
   (`pending`, `created`, `failed`, `uncertain`) and, on failure, `failure` and
   `leftovers`. The Agent can return within its 55-second budget while the browser
   polls.

Publishing stops at the first failed write. It does not retry or undo earlier
writes. `leftovers` lists items that were created, or that may exist (`uncertain`),
so the user can reconcile them. Once a plan is claimed, its revision is fixed.

### Errors before the first write

These use the M1 workflow error shape and claim nothing, so the same approval can
be published after the user fixes the problem.

| Status | `code` | `step` | When |
| --- | --- | --- | --- |
| 409 | `approval_required` | `validate` | The revision is not current or not approved |
| 409 | `destination_required` | `issue` | Approval attempted with an unresolved destination |
| 409 | `reconnect_required` | `issue`, `event` or `summary` | A required grant is missing, expired or revoked |
| 409 | `destination_unavailable` | `issue` | The approved Trello list is gone or no longer writable |
| 503 | `provider_unavailable` | per provider | A transient connection failure; the grant is kept |

For Calendar the response is exactly
`{"error":{"code":"reconnect_required","message":"Reconnect Calendar to publish.","retryable":false,"step":"event","leftovers":[]}}`.

Failures after the claim are recorded in `execution.failure` with code
`provider_error`, `provider_uncertain`, `reconnect_required`,
`provider_unavailable` or `session_ended`.

## Quick schedule

`POST /api/workflows/scheduled-issues` is the M2 version of the M1 workflow.
It uses the signed-in user's own connections, so it works in Kickoff mode.
The body is M1's `{title, start, end}` plus `trello_list_id` (from
`GET /api/destinations/trello/lists`) and `summary_folder`. It keeps M1's order,
compensation and `step`/`leftovers` errors. Before writing, it returns the
`409`/`503` errors above. M1's `/workflows/scheduled-issues` is unchanged and
remains disabled in Kickoff mode.

## What's left before a date

`GET /api/progress/whats-left` answers Scenario 2 from the user's published
plans. It only reads.

- **Trello tasks:** cards created by a published plan whose due date is on or
  before `cutoff_date`, including overdue ones, and that are still open in their
  approved list. A card moved to another list or archived counts as done.
  Owner and due date come from the approved plan, because the issue-tracker
  contract stores only a title.
- **Calendar events:** events created by a published plan that start between
  now and the end of `cutoff_date` in `timezone`, read with `list_upcoming` so
  a rescheduled event shows its current time. Other events on the user's
  calendar are left out.
- Each item has `id`, `provider`, `title`, `due_at` (a date for tasks, an
  RFC 3339 start for events), `owner`, `url` (Trello card link or null),
  `plan_id` and `assignment_title`. Items are sorted by `due_at`.
- `summary` is a short sentence such as "2 tasks and 1 event left before Dec 6."
- If Trello or Calendar is disconnected or unavailable, it appears in
  `missing_providers`, the summary asks the user to reconnect, and the other
  provider's items are still returned.

`cutoff_date` must be within a year. An unknown `timezone` returns `422`.

## Storage, deletion and limits

Migration `006_kickoff_plans` adds `kickoff_plans`, `kickoff_plan_revisions` and
`kickoff_plan_executions`. Rows belong to the account rather than a session, so
drafts survive logout. The runtime role can insert and update them but cannot
delete them. When the operator removes an account row after reconciling
in-flight work, the plan rows are removed with it (`ON DELETE CASCADE`).

Known limits in this revision:

- If the API stops during publishing, the execution stays `running`. Reconcile
  it from the recorded items before changing it by hand.
- Card owner and due date are only in the card title, until the issue-tracker
  contract has fields for them.
- What's left only includes items created through Kickoff plans, and checks at
  most 100 open cards per Trello list.

## Verification

`uv run pytest -q tests/test_kickoff_plans.py tests/test_kickoff_quick_schedule.py tests/test_kickoff_progress.py`
covers drafting, approval binding, edits that require re-approval, two users,
reconnect before any write, a removed list, session end mid-publish, partial
failure leftovers, duplicate publish, plans surviving logout, Trello list
filtering, per-user provider construction that ignores the shared `TRELLO_*`
settings, and what's left (cutoff, closed cards, other users, a disconnected
provider, the Agent route). Provider calls are simulated.
