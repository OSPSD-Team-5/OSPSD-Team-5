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
| Browser | `POST /api/workflows/scheduled-issues` | session + CSRF | Quick schedule. M1 body plus `trello_list_id` and `summary_folder`; `201` M1 `ScheduledIssue` response |
| Browser | `GET /api/progress/whats-left?cutoff_date=YYYY-MM-DD` | session | `WhatsLeft`. Optional `question` (echoed) and `timezone` (IANA, default `UTC`) |
| Agent | `POST /api/internal/runs/{run_id}/turns/{turn_id}/plans` | `chat` run token | `201 PlanView`. Body `{plan}`. Safe to retry: the same run and turn return the saved plan with `200` |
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
  "summary_folder": "</Kickoff/HW4, or null until chosen>"
}
```

- Each task becomes one Trello card. The issue-tracker contract only has a title,
  so the owner and due date go in the title: `[Due 12/2 - Niriti] Write the design`.
  `owner` and `due_date` are optional (`[Niriti] Write the design`, or just the
  title). The plan and the Dropbox summary also keep them as separate fields.
  This matches the #73 Agent adapter, which omits `trello_list_id` and
  `summary_folder` and may leave `due_date` unset.
- Each event is created on the user's primary Google Calendar. Times use the
  shared Calendar validation.
- One Markdown summary, `kickoff-plan-{plan_id}.md`, is saved in `summary_folder`
  in the user's Dropbox. It lists each card and event ID.
- At most 50 tasks and 50 events. IDs are unique within a plan.

When a revision is saved, the API resolves the Trello list with the user's own
grant and stores its label (`Board / List`). It rejects a list the user can't
write to with `422`. If Trello is not connected yet, it saves the revision with
`label: null`. Each destination also records `account_id`, the connected
provider account, and it is part of the revision digest. A provider that is not
connected is saved with `account_id: null`. Approval is refused until every
destination has an ID, a label and an account. After connecting a provider, save
the plan again to bind the account.

Trello's list read clears the stored Trello credential only when Trello answers
`401` with the body `invalid token` (`409 reconnect_required`). Any other `401`
keeps the credential and returns `503`.

## Approval and publishing

1. The Agent drafts with `POST …/turns/{turn_id}/plans` and revises with
   `…/revisions`. If the Agent loses the create response, it retries with the same
   turn ID and gets the same `plan_id`. The browser can also edit. Each edit names
   `base_revision`, so a stale edit returns `409` instead of overwriting newer work.
2. The browser shows the `PlanView` and approves it with
   `{revision, digest}`. A digest that no longer matches returns `409`.
   A run token cannot approve. The approval is bound to that browser session.
   `approved` in `PlanView` and `PlanList` means approved by the reader's own
   session. After logout, or in another browser, the user approves again.
3. After approval, the UI asks the Agent to publish in a new request. The Agent
   calls `…/publish` with the approved revision. The API:
   - returns the recorded `PlanExecution` if this plan was already claimed
     (a repeated request never writes twice);
   - otherwise requires the current revision to be approved by the session that
     started this run (the claim enforces this too);
   - checks every required connection, that each is still the approved account,
     and that the approved Trello list is still writable, before any write;
   - claims execution atomically, then creates cards, then events, then the summary.
   Before each write it rechecks the initiating session and that the connection is
   still the approved account.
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
| 409 | `approval_required` | `validate` | The revision is not current, or not approved by this run's session |
| 409 | `destination_required` | `issue` or `summary` | Approval attempted with an unchosen or unresolved destination |
| 409 | `reconnect_required` | `issue`, `event` or `summary` | A required grant is missing, expired or revoked (at approval: the destination has no connected account yet) |
| 409 | `destination_unavailable` | `issue`, `event` or `summary` | The approved Trello list is gone or no longer writable, or the provider is now connected to a different account |
| 503 | `provider_unavailable` | per provider | A transient connection failure; the grant is kept |

For Calendar the response is exactly
`{"error":{"code":"reconnect_required","message":"Reconnect Calendar to publish.","retryable":false,"step":"event","leftovers":[]}}`.

Failures after the claim are recorded in `execution.failure` with code
`provider_error`, `provider_uncertain`, `reconnect_required`,
`provider_unavailable`, `destination_unavailable` or `session_ended`.

## Quick schedule

`POST /api/workflows/scheduled-issues` is the M2 version of the M1 workflow.
It uses the signed-in user's own connections, so it works in Kickoff mode.
The body is M1's `{title, start, end}` plus `trello_list_id` (from
`GET /api/destinations/trello/lists`) and `summary_folder`. Like M1 it returns
`201`. The session (`401`) and CSRF token (`403`) are checked before the body is
validated (`400`/`422`). It keeps M1's order, compensation and
`step`/`leftovers` errors. Before writing, it returns the `409`/`503` errors
above. M1's `/workflows/scheduled-issues` is unchanged and remains disabled in
Kickoff mode.

## What's left before a date

`GET /api/progress/whats-left` answers Scenario 2 from the user's published
plans. It only reads.

- **Trello tasks:** cards created by a published plan whose due date is on or
  before `cutoff_date`, including overdue ones, and that are still open in their
  own approved list. Each card is checked only against its plan's list. A card
  moved to another list or archived counts as done. Tasks without a due date are
  left out.
  Owner and due date come from the approved plan, because the issue-tracker
  contract stores only a title.
- **Calendar events:** events created by a published plan that start between
  now and the end of `cutoff_date` in `timezone`, read with `list_upcoming` so
  a rescheduled event shows its current time. Other events on the user's
  calendar are left out.
- Each item has `id`, `provider`, `title`, `due_at` (a date for tasks, an
  RFC 3339 start for events), `owner`, `url` (Trello card link or null),
  `plan_id` and `assignment_title`. Items are sorted by time: an event by its
  start instant in UTC, a task by the start of its due day in `timezone`.
- `summary` is a short sentence such as "2 tasks and 1 event left before Dec 6."
- `missing_providers`: Trello or Calendar needs reconnecting. The summary asks
  the user to reconnect.
- `unavailable_providers`: a read failed for now (an outage, a rate limit, or one
  Trello list that cannot be read). The summary says to try again shortly, not
  to reconnect.
- `unconfirmed`: tasks due by the cutoff whose open status could not be
  confirmed, in the same item shape. This covers a list or card that failed to
  read, and a card that is still open but was moved out of its approved list:
  moving a card does not mean it is finished. Other lists' results are still
  returned.

A card not found among its list's open cards is looked up directly in Trello
(`GET /1/cards/{id}`; the issue-tracker contract has no card status). An archived
or deleted card counts as done and is left out. A card still open in its list
beyond the first page (100 cards) is listed normally. At most 25 cards are
looked up per request; any others are unconfirmed.

`cutoff_date` must be within a year of today in `timezone`. An unknown
`timezone` returns `422`.

## Storage, deletion and limits

Migration `006_kickoff_plans` adds `kickoff_plans`, `kickoff_plan_revisions` and
`kickoff_plan_executions`. It is not part of the initial set (001–005 and 040)
and must be applied before Track 2 is deployed. `kickoff_plans` is unique on
`(user_id, origin_run_id, origin_turn_id)`; `kickoff_plan_revisions.approved_session`
holds the approving session's hash. Rows belong to the account rather than a session, so
drafts survive logout. The runtime role can insert and update them but cannot
delete them. When the operator removes an account row after reconciling
in-flight work, the plan rows are removed with it (`ON DELETE CASCADE`).

Known limits in this revision:

- If the API stops during publishing, the execution stays `running`. Reconcile
  it from the recorded items before changing it by hand.
- Card owner and due date are only in the card title, until the issue-tracker
  contract has fields for them.
- What's left only includes items created through Kickoff plans, not other
  cards or events in the connected accounts. Its empty state says so.

## Verification

`uv run pytest -q tests/test_kickoff_plans.py tests/test_kickoff_quick_schedule.py tests/test_kickoff_progress.py`
covers drafting, retried drafting, approval binding, edits that require
re-approval, two users, approval bound to one session (logout and a second
browser), Agent-shaped drafts without due dates or folders, reconnect before any
write, a changed account before and during publishing, a removed list, session
end mid-publish, partial failure leftovers, duplicate publish, plans surviving
logout, Trello list filtering and `401` handling, quick schedule auth order,
per-user provider construction that ignores the shared `TRELLO_*` settings, and
what's left (cutoff, archived and deleted cards, other users, reconnect versus
outage, an open card moved out of its list, a card lookup that fails or needs
reconnecting, one failing list, a full page of cards, undated
tasks, mixed time zone offsets, the cutoff limit in the user's time zone, the
Agent route). Provider calls are simulated.
