# Team 5: composing Calendar, issue tracker, and storage

M2 Track 5 proposal: [Kickoff infrastructure and operational readiness](docs/HW3_TRACK5_DESIGN.md),
with [Track 5 work-item drafts](docs/HW3_TRACK5_WORK_ITEMS.md). These are pending
team review; the M1 implementation and evidence below retain their original scope.

| Item | Value |
| --- | --- |
| Status | **Reviewed by the team and Team 4; deployed and verified on `demo` (2026-11-19).** Endpoint in [PR #53](https://github.com/juno-junhyuk-lee/OSPSD-Team-5/pull/53), issue adapter in [PR #52](https://github.com/juno-junhyuk-lee/OSPSD-Team-5/pull/52) (merged), Calendar selection in [PR #54](https://github.com/juno-junhyuk-lee/OSPSD-Team-5/pull/54) and the `team5-calendar` package in [PR #57](https://github.com/juno-junhyuk-lee/OSPSD-Team-5/pull/57) (both merged), Team 3's and Team 1's storage packages with a storage selector in [PR #55](https://github.com/juno-junhyuk-lee/OSPSD-Team-5/pull/55), all merged into `hw3/milestone-1` (`dc57c61`, 2026-11-18). Deployed from `hw3/milestone-1` at `e44a105` (2026-11-19) after [PR #60](https://github.com/OSPSD-Team-5/OSPSD-Team-5/pull/60) (Cloud Run wiring) and [PR #61](https://github.com/OSPSD-Team-5/OSPSD-Team-5/pull/61) (repository move fix); hosted evidence in [HW3_HOSTED_DEPLOYMENT.md](docs/HW3_HOSTED_DEPLOYMENT.md#hosted-evidence-2026-11-19). Behavior below describes that commit. Per-vertical detail lives in [WORKFLOW.md](docs/WORKFLOW.md), [ISSUE_TRACKER_INTEGRATION.md](docs/ISSUE_TRACKER_INTEGRATION.md), [HW3_CALENDAR_HANDOFF.md](docs/HW3_CALENDAR_HANDOFF.md) and [HW3_STORAGE.md](docs/HW3_STORAGE.md) and [HW3_STORAGE_TEAM1_INTEGRATION.md](docs/HW3_STORAGE_TEAM1_INTEGRATION.md); this document holds the combined design and links to them instead of repeating them. |
| Milestone | HW3 Milestone 1, "Compose the Services", due November 18, 2026, before class; submitted November 19 with one slack day |
| Owner | Member 5 (Ka Pui) coordinates; each section names the member who owns the code |
| Previous design | HW2 shared Calendar adoption: [docs/HW2_DESIGN.md](docs/HW2_DESIGN.md) |

## Goal and scope

One API operation turns a task into a tracked, scheduled, documented piece of work. A caller sends a title and a time slot. The service creates an issue, books a calendar event with the same title, writes a Markdown summary that links both, stores the summary, and returns all three references in one result.

The handout requires fixed steps with no language model, our own implementation for our vertical (Calendar), another team's implementation for each of the other two, configuration-only implementation swapping, failures reported in our HW1 error model with the failed step, deployment through our HW2 pipeline, and one test account with credentials outside the repository.

Not in scope for this milestone: a language model, an interface, more than one user, or more than this one scenario. Milestone 2 extends this document with the product, interface, agent, and real-user security.

**Why this workflow.** Each step writes to a different vertical and depends on the one before it: the summary needs both IDs. That makes every partial failure the handout asks about reachable, and the result is easy to check directly in each provider.

**Which steps need judgment later.** Today the caller supplies the title and time slot. In Milestone 2 an agent can choose those (what to call the task, which free slot to book, what the summary says). Validation, write order, compensation and error reporting stay fixed code, because they protect provider state.

**If another team's service is unavailable.** The operation fails before or at that step with a documented error, and nothing is faked or replaced silently. For a longer outage we switch to another team's implementation through configuration (the same setting-based selection all three verticals use) and tell the owning team.

## How the system fits together

```mermaid
flowchart LR
    caller["Caller<br/>(curl, test script)"] -- "POST /workflows/scheduled-issues<br/>bearer token" --> api
    subgraph run["Team 5 API service (Cloud Run, project ospsd-team5)"]
        api["Workflow endpoint<br/>validate, order steps, compensate,<br/>map errors (app/workflow.py)"]
        api --> ip["IssueProvider<br/>issue-tracker-contract 1.1.0<br/>Team 4's TrelloIssueProvider,<br/>imported package (PR #52)"]
        api --> cs["CalendarService<br/>calendar-contract v0.1.0<br/>our team5-calendar package (PR #57)"]
        api --> ss["SummaryStore<br/>cloud-storage-api 0.3.1<br/>Team 3's or Team 1's Dropbox package,<br/>chosen by STORAGE_IMPLEMENTATION (PR #55)"]
    end
    ip -- "Trello REST API" --> tr["Team 5 test Trello list"]
    cs -- "Google Calendar API" --> gc["Test account's<br/>primary calendar"]
    ss -- "Dropbox API" --> db["Team 5 Dropbox account<br/>(folder STORAGE_ROOT_PATH)"]
    sm[("Secret Manager<br/>Google OAuth token, API bearer token,<br/>Trello key and token,<br/>Dropbox app key, secret, refresh token")] -.-> run
```

All three verticals run inside one FastAPI application. Separate boxes are separate contract boundaries, not separate services.

| Vertical | Shared contract | Implementation | Selected by | Owner |
| --- | --- | --- | --- | --- |
| Calendar | `calendar-contract` tag `v0.1.0` (`db73e62`) | our `team5-calendar` package (the HW2 Google adapters, packaged in PR #57 and released as `team5-calendar-v0.1.0`; Teams 1 and 4 import the same package) | `CALENDAR_IMPLEMENTATION=google` (PR #54) | Member 2 (Jim) |
| Issue tracker | `issue-tracker-contract` tag `issue-tracker-contract-v1.1.0` (`18fb7ae`) | Team 4's `team-4-issue-tracker-trello` package, tag `team-4-issue-tracker-trello-v1.0.0` (`c88ce2f`), run in our process against our Trello list. Still Team 4's latest package tag on 2026-11-17: `team-4-trello-impl/` is unchanged on their `main` since `c88ce2f` | `ISSUE_TRACKER_IMPLEMENTATION=team4_trello` (PR #52) | Member 3 (Juno) |
| Cloud storage | `cloud-storage-api` tag `0.3.1` (`664afc9`; its package metadata says `0.2.0`) | Team 3's `dropbox-client-impl` and `cloud-storage-client-api` packages at commit `fde60d4` (no release tag yet), or Team 1's `team1-dropbox-storage` 0.1.0 (`Dayana20/sandbox` at `784be97`); both run in our process against Team 5's Dropbox account with the same SDK client | `STORAGE_IMPLEMENTATION=team3_dropbox` (default) or `team1_dropbox`; an unknown value fails before any write and never falls back to the other package; settings `STORAGE_ROOT_PATH` and `DROPBOX_*` (PR #55) | Member 4 (Kristie) |
| Composition | none (our endpoint) | `app/workflow.py` | not configurable | Member 1 (Niriti) |

Credentials never enter the repository. Locally they come from git-ignored files and environment variables. In the deployment they come from Secret Manager through the HW2 Terraform configuration. The issue tracker needs our Trello key, token and list ID (`TRELLO_API_KEY`, `TRELLO_TOKEN`, `TRELLO_LIST_ID`), kept locally in ignored `.env.trello`. Storage needs Team 5's Dropbox app key and secret (`DROPBOX_APP_KEY`, `DROPBOX_APP_SECRET`) and a refresh token (`DROPBOX_REFRESH_TOKEN`, or an absolute path in `DROPBOX_TOKEN_FILE`), plus `STORAGE_ROOT_PATH` and `PYTHON_DOTENV_DISABLED=1`, because Team 3's package otherwise loads a `.env` file when imported. The Trello and Dropbox secrets follow the HW2 pattern (wired in PR #60): Terraform creates each secret without a value and gives Cloud Run access to it, and the value is added with `gcloud secrets versions add`. No secret value passes through Terraform variables, so none appears in Terraform state or deployment logs.

### A request traced end to end

```http
POST /workflows/scheduled-issues
Authorization: Bearer <from Secret Manager>
Content-Type: application/json

{"title": "Fix login bug", "start": "2030-01-07T15:00:00Z", "end": "2030-01-07T15:30:00Z"}
```

The `step` column is the value an error reports. IDs below are illustrative; the hosted evidence records real ones.

| `step` | Call | Intermediate state |
| --- | --- | --- |
| `validate` | none; checks the title against both contracts (issue: 1 to 256 characters with a non-space; Calendar: not blank) and the times against the Calendar contract's start/end rules | nothing written |
| `issue` | `IssueProvider.create_issue(title)` → Team 4's package → Trello (one attempt; timeout fixed by the package) | issue `T4-123` exists |
| `event` | `CalendarService.create(CreateEvent(title, start, end))` → Google | event `abc123` exists |
| `summary` | `render_summary(issue, event)` (pure function: Markdown from provider-confirmed values, titles escaped, IDs in code spans), then `SummaryStore.save_summary(name, markdown)` → Team 3's package → Dropbox (one upload, SDK retries off), then a download compared byte for byte | file `scheduled-issue-T4-123-abc123.md` exists and matches |

The summary name comes from the issue and event IDs (`summary_name` in `app/workflow.py`), so it is unique per attempt and can be found again from the IDs in `leftovers`.

Success is `201`:

```json
{
  "issue": {"id": "T4-123", "title": "Fix login bug"},
  "event": {"id": "abc123", "title": "Fix login bug", "start": "2030-01-07T15:00:00Z", "end": "2030-01-07T15:30:00Z"},
  "summary": {"id": "scheduled-issue-T4-123-abc123.md", "markdown": "# Fix login bug\n…"}
}
```

If storage definitely fails (for example, Dropbox denies permission), the service deletes the event, then the issue, and returns `502`:

```json
{
  "error": {
    "code": "provider_error",
    "message": "Summary storage failed.",
    "retryable": false,
    "step": "summary",
    "leftovers": []
  }
}
```

## Decisions with the largest effect

### 1. Depend only on the shared contracts; choose each implementation by a setting

- **Constraint:** we must use another team's implementation for two verticals, and swapping teams must need no code change.
- **Approach:** the endpoint depends only on contract types (`IssueProvider`, `CalendarService`, `SummaryStore` over `DocumentStorage`). A dependency factory reads a setting and returns the implementation. Both other-team verticals import the other team's package and run it in our process against our own provider account:
  - **Issue tracker:** Team 4's package against our Trello list (PR #52). This follows Tyler's November 15 clarification of the TA's expectation, and replaced an earlier HTTP adapter that could not pass `fresh=True` through Team 4's cached API.
  - **Storage:** Team 3's package against our Dropbox account (PR #55). It replaced an earlier HTTP adapter for Team 3's hosted service after Hari answered in the course help channel that a package dependency is required.
- **Alternative:** call each team's hosted service over HTTP. It keeps provider credentials with the other team, but the course does not count it as using their implementation, and Team 4's cached reads broke `fresh=True`.
- **Tradeoff:** we own the Trello and Dropbox credentials and inherit each package's behavior: Team 4's fixed timeout, and Team 3's `.env` loading on import, which we turn off. A swap now means a different package plus a setting that selects it, not just a URL. Both storage packages declare the shared contract with slightly different Git URLs, so `pyproject.toml` unifies `cloud-storage-api` with one narrow `override-dependencies` entry, and Team 1's exact Dropbox SDK pin (`12.1.0`) applies to both.
- **Revisit when:** either storage team tags a release, or changes the shared contract or its SDK pin; then recheck the override and the certainty rules below.

### 2. Never retry a write; undo only after a definite failure; report what may remain

- **Constraint:** the Calendar and issue-tracker contracts both report an uncertain write as a non-retryable `provider_error` and forbid retrying it; we apply the same rule to storage. No vertical gives us an idempotency key we have verified.
- **Approach:** each write runs once. If a later step *definitely* did nothing, earlier writes are deleted newest first (a `not_found` during cleanup counts as removed). If a write's outcome is *uncertain*, nothing is deleted. The error lists every resource that may still exist (`leftovers`, each `created` or `uncertain`). `retryable` is true only when the failed step allows a retry **and** nothing from this attempt remains.
- **Storage certainty (PR #55):** a storage failure counts as definite only for a typed rejection (name conflict, permission, invalid input or operation, size, not found) or a connection that could not be opened (connect timeout or new-connection failure, read from the exception's type chain, never its message). Anything else, and any failure after the upload was acknowledged, is uncertain. These rules depend on Team 3's pinned commit and must be rechecked when it or the Dropbox SDK changes. Team 1's package uses the shared contract's generic, more conservative classification, so Team 3's exception-chain rules never classify a Team 1 failure.
- **Alternative:** retry with idempotency keys (Team 4's package has tagged-creation helpers we leave disabled), or a saga that records state and finishes later.
- **Tradeoff:** an uncertain failure needs a person to reconcile, guided by `leftovers`. In return, the workflow never automatically retries an uncertain write and never claims unfinished work succeeded. Resubmitting the whole request can still create another issue and event (see the retry case below).
- **Revisit when:** all three implementations offer idempotency we can verify across restarts.

### 3. One title for issue and event; the summary uses provider-confirmed values

- **Constraint:** the summary must link the real records, and the two contracts limit titles differently.
- **Approach:** validate the title against both contracts before any write, then render the summary only from values the providers returned.
- **Alternative:** separate issue and event titles, or render from the request.
- **Tradeoff:** a slightly stricter title rule. In return, the summary cannot disagree with the providers.
- **Revisit when:** the Milestone 2 product needs different titles.

### Boundaries and rules that must hold

- Input is validated once, in step 1, before any write. Contract-level validation inside adapters is a second guard, not the main one.
- Implementations are built in `app/workflow_dependencies.py` from settings. Trello and storage settings and the Calendar selector are checked during dependency resolution, so a missing one fails with `503` before any write. Google authorization has two cases. In the deployed (hosted) service, startup reads `CALENDAR_TOKEN_FILE` and checks its fields and scopes, so a missing or malformed credential file stops the service from starting, before any issue can be created. A revoked refresh token passes those local checks and is rejected by Google only at `step: event`, after the issue exists; the issue is then deleted, or listed in `leftovers` if cleanup fails. Ordinary access-token expiry is refreshed in memory automatically.
- Remote error messages are never forwarded. Messages are fixed text and logs are sanitized (HW1 Level 5 rules).
- Even when a dependency fails: no write is retried, no uncertain write is undone, and `retryable` is never true while anything from the attempt may remain.

### Operations we need beyond the shared contracts

| Need | Calendar | Issue tracker | Storage |
| --- | --- | --- | --- |
| Create | `create` | `create_issue` | `save_summary` (our `SummaryStore` protocol) |
| Delete, for compensation | `delete` | `delete_issue` | not needed: storage is the last step |
| Find, to reconcile an uncertain write | by ID only | by ID only (`get_issue(fresh=True)` reads Trello directly) | the error gives the known path in the summary leftover's `path` (its `id` stays `null`); `SummaryStore` exposes only `save_summary`, so reconciliation is manual today |
| Verify a write | not done | not done | every summary is downloaded and compared byte for byte before success (PR #55) |

### Mismatches with other teams' implementations

| Date found | Team | Mismatch | Effect | Reported |
| --- | --- | --- | --- | --- |
| 2026-11-12 | Team 4 | The contract's `get_issue(fresh=True)` could not be expressed over Team 4's HTTP API, whose reads were cached for 30 s | Resolved on 2026-11-15 by importing Team 4's package, which has no cache | Not needed after the switch |

## What could go wrong

| Failure | Trigger | State left behind | Caller sees | Recovery | Test |
| --- | --- | --- | --- | --- | --- |
| Invalid input | Blank title, `end` before `start` (`422`), or malformed or empty JSON (`400`) | nothing | `422` or `400`, `step: validate`, `retryable: false`. Checked before any provider setting, so this holds even with Trello unconfigured (PR #59) | fix the request | `tests/test_workflow.py` |
| Trello token rejected | Expired or revoked key or token (Trello `401`/`403`, which Team 4's package reports as `ACCESS_DENIED`) | nothing | `403`, `step: issue`, `retryable: false` | replace the token in Secret Manager | controlled fake |
| Trello fails | Outage, rate limit, list removed, or another definite rejection | nothing | `502`, `step: issue`, `retryable: false` | retry later, or fix the list | controlled fake |
| Issue response lost | Timeout after send | issue may exist | `502`, `step: issue`, leftover issue `uncertain`, `retryable: false` | check Trello by title before retrying | controlled fake |
| Google credential file unusable | Deployed service: `CALENDAR_TOKEN_FILE` missing, malformed, or without the required scopes | nothing (the service does not start) | no response; the revision fails to start | fix the secret, then redeploy | `tests/test_hosted_runtime.py` |
| Google token revoked | Refresh token revoked or expired; Google rejects it at the event step (ordinary access-token expiry is refreshed automatically) | issue deleted by compensation, or listed in `leftovers` if cleanup fails | `503` `provider_unavailable`, `step: event`, `retryable: false` | run `scripts/google_calendar_auth.py`, update the secret | HW2 Level 5 auth-failure test, plus workflow fake |
| Event response lost | Timeout after Google receives the insert | issue exists, event may exist | `502`, `step: event`, leftovers issue `created`, event `uncertain`, `retryable: false` | find the event by title and time in Google Calendar; delete both by hand or keep both. Two events with the same title and time cannot be told apart, because the shared Calendar contract has no field for a request ID (open question 7) | controlled fake |
| Storage rejects the summary | Team 3's package reports a definite rejection (name conflict, permission, invalid input or operation, size, not found), or the connection to Dropbox could not be opened | event then issue deleted | `502`, `step: summary`, `leftovers: []`, `retryable: false` | fix the cause, then send a new request | controlled: injected Dropbox SDK failures through Team 3's real error translation (PR #55) |
| Storage misconfigured | Unknown `STORAGE_IMPLEMENTATION`, missing or invalid `STORAGE_ROOT_PATH` or Dropbox credentials, or `PYTHON_DOTENV_DISABLED` not `1` | nothing (checked before the issue is created) | `503`, `step: summary`, `leftovers: []` | fix configuration | `tests/test_storage_package.py`, `tests/test_workflow.py` (PR #55) |
| Storage response lost or unverified | Read timeout, lost reply, unrecognized error, any failure after the upload was acknowledged, or downloaded bytes differ | issue and event exist, summary may exist | `502`, `step: summary`, leftovers issue+event `created`, summary `uncertain` with its `path`, `retryable: false` | look for the file at that path in Team 5's Dropbox; finish or delete by hand | controlled, as above |
| Compensation fails | Delete call fails after a definite failure | records that could not be deleted | original error, with those records in `leftovers` | delete by hand using the IDs | controlled fake |
| Service stops mid-request | Instance restart or request timeout between steps | earlier writes, with no record on our side | connection error, no body | find records by title in each provider; accepted risk for one test account | none; documented limit |
| Missing or wrong bearer token | Caller omits the token, or sends a wrong one (deployed service) | nothing | `401` in the shared three-field shape (`code`, `message`, `retryable`), without `step` or `leftovers`, because authentication runs before the workflow | send the right token | `tests/test_hosted_runtime.py` (not workflow-specific) |
| Same request sent twice | Client resends after a timeout | two issues and two events | two successful results | delete the duplicate by hand; accepted risk until idempotency (open question 3) | none; documented limit |
| Issue tracker or Calendar not configured | Missing `TRELLO_*` setting, or `CALENDAR_IMPLEMENTATION` not `google` | nothing | `503` before any write, `step: issue` or `step: event`, `leftovers: []` | fix configuration | dependency test |

**The handout's retry case** (event created, summary save fails, caller retries): after a *definite* storage failure, the event and issue are deleted and `leftovers` is empty, so a retry cannot duplicate anything; `retryable` is still false, because PR #55's store reports every definite storage failure as non-retryable (a name conflict, for example, would fail again). After an *uncertain* storage failure, both records stay, `retryable` is false, and the caller gets their IDs and the summary's path. The caller should not resend the request: a new request creates a new issue and event, so the service cannot recognize it as a retry. A safe automatic retry needs the caller to send an idempotency key that the service stores with the IDs, plus a storage read to check for the summary; both are open question 3.

**Error shape:** every error from the endpoint carries `step` and `leftovers`, including request validation (`400`/`422`, `step: validate`) and the configuration `503`s. Niriti fixed this in PR #53 (`70f9286`, 2026-11-17) after Jim's review; the full suite passes at that commit (808 passed, 58 skipped). Two exceptions remain. Authentication failures keep the shared three-field `401`, as documented in the failure table. Juno's review of #53 found that provider settings were checked before request validation, so with Trello unconfigured, invalid input returned `503` `step: issue`. Niriti fixed this in PR #59 (merged 2026-11-18): the request is validated before any provider is built, with 24 regression tests through the normal route wiring.

## Verification plan

| Check | Kind | Evidence |
| --- | --- | --- |
| Step order, Markdown, compensation, error mapping | Controlled: fakes for all three contracts | `tests/test_workflow.py` in CI on the submitted commit |
| Each adapter against its contract | Controlled | `tests/` for PRs #52, #54, #55 and #57; #52 and #55 also have live probe records (Trello; Team 3's and Team 1's packages against Team 5's Dropbox). Full suite on the merged branch: 972 passed, 58 skipped (PR #55) |
| Full workflow, run locally | Real providers, test account | done 2026-11-16 at `e2616dd` (PR #55, [WORKFLOW.md](docs/WORKFLOW.md#local-real-provider-workflow-evidence)): `201`, then a fresh issue read, a Calendar read, exact summary bytes, and cleanup confirmed absent. Read by our own scripts; nobody has yet checked the records in the provider web pages |
| Full workflow through the **deployed** endpoint | Real providers, test account | response body; the issue seen in Trello, the event in Google Calendar, the file in Team 5's Dropbox, each checked directly, not through our API. **Done 2026-11-19:** Team 3 at `f201764` (Juno, Deploy [44583149056](https://github.com/OSPSD-Team-5/OSPSD-Team-5/actions/runs/44583149056)), then Team 1 and Team 3 at `e44a105` (Deploy [44602278015](https://github.com/OSPSD-Team-5/OSPSD-Team-5/actions/runs/44602278015), [44603372843](https://github.com/OSPSD-Team-5/OSPSD-Team-5/actions/runs/44603372843)): `201`, card, event and summary found, summary SHA-256 matching the response ([evidence](docs/HW3_HOSTED_DEPLOYMENT.md#hosted-evidence-2026-11-19)). Checked by API reads with our own credentials; nobody viewed them in the provider web pages |
| Swap storage from Team 3 to Team 1 | Real, configuration only | the deployment diff shows only a setting change; the same workflow run with the file found in Team 1 storage. Local run done 2026-11-17 at `bf66e7f` ([evidence](docs/HW3_STORAGE_TEAM1_INTEGRATION.md#step-6-local-configuration-only-swap-evidence)): only `STORAGE_IMPLEMENTATION` changed, and both runs returned `201` with issue, event and exact summary bytes read back, then cleanup confirmed. Those runs predate #59. **Deployed swap done 2026-11-19:** revisions `00010-ccc` (Team 1) and `00011-jdz` (Team 3) share image `sha256:d8ca8a72…` and differ only in `STORAGE_IMPLEMENTATION`; both runs returned `201` with the summary found under that package |
| Controlled failure | The handout's case (event created, summary save fails) against real Trello and Google: a definite storage failure caused by configuration. The selector accepts only `team3_dropbox` and `team1_dropbox`, so the failure must come from a storage setting, not a third implementation. Niriti owns this run | the caller receives the documented error with `step: summary`, and compensation is confirmed in the providers: the issue and event are gone from Trello and Google. **Done 2026-11-19** on `demo`, not a separate `verify` deployment, following [HW3_HOSTED_DEPLOYMENT.md section 6](docs/HW3_HOSTED_DEPLOYMENT.md#6-controlled-storage-failure): `STORAGE_ROOT_PATH` pointed at a Dropbox file (Deploy [44603958321](https://github.com/OSPSD-Team-5/OSPSD-Team-5/actions/runs/44603958321)); response `502`, `step: summary`, `leftovers: []`; no card, event or summary found; setting restored (Deploy [44604506844](https://github.com/OSPSD-Team-5/OSPSD-Team-5/actions/runs/44604506844)) and the file deleted |
| Cleanup | Real | all test records deleted, confirmed by direct provider reads. **Done:** every hosted run has a `_CLEANUP.json` with `all_absent: true` ([evidence](docs/HW3_HOSTED_DEPLOYMENT.md#hosted-evidence-2026-11-19)) |

Success means observable provider records plus the documented API result, never our own logs alone. Each record is checked directly against its provider (Trello, Google Calendar, and Team 5's Dropbox folder) with our own credentials, not through our API or the other teams' packages.

## Open questions

1. ~~Does calling Team 3's hosted storage service count as using their implementation?~~ Resolved 2026-11-16: Hari said in the course help channel that a package dependency is required, so PR #55 imports Team 3's package.
2. ~~How does storage swap to Team 1?~~ Answered 2026-11-17 by Kristie in PR #55: Team 1 supplied a namespaced package (`784be97`), and `STORAGE_IMPLEMENTATION` selects it. Deployed swap done 2026-11-19 (see Verification plan).
3. Should callers send an idempotency key, and should the storage adapter read before writing, so a retry after an uncertain write becomes safe?
4. Does the controlled failure need to run on the deployed service, or is a local run with a failing implementation enough? (ask staff) We ran it on the deployed `demo` service on 2026-11-19, so this no longer blocks submission.
5. Who runs the deployment through the HW2 pipeline, and which settings and secrets does the workflow add (`TRELLO_*`, `STORAGE_ROOT_PATH`, `DROPBOX_*`, `PYTHON_DOTENV_DISABLED`; the Terraform service does not wire them yet)? (Member 1 owns deployment per PR #52 and #55) Answered: Juno and Niriti deployed through the HW2 pipeline; PR #60 wires `TRELLO_*`, `DROPBOX_*` (Secret Manager, pinned versions), `STORAGE_IMPLEMENTATION`, `STORAGE_ROOT_PATH` and `PYTHON_DOTENV_DISABLED` into Cloud Run.
6. ~~How does the deployed service keep the Google token fresh?~~ Answered 2026-11-17 by Jim for the implementation: the workflow uses `get_calendar_service`, so the hosted behavior applies (startup checks, then in-memory refresh that never writes back to the mounted secret). Confirmed on the deployed service 2026-11-19: hosted runs created and deleted Calendar events with the mounted token.
7. Should each event carry a request ID so an operator can find it after an uncertain write? The shared Calendar contract has only `title`, `start` and `end`. Options: add the issue ID to the event title (changes decision 3), or propose an optional field in `calendar-contract` that the Google adapter stores as a private extended property (needs Teams 2 and 7). Raised by Team 4; not planned for Milestone 1. (Member 2)

## How to call it

Deployed endpoint (`demo`, commit `e44a105`):

```text
POST https://team5-calendar-demo-dnuukwp5ga-uc.a.run.app/workflows/scheduled-issues
```

**Bearer token.** Every request needs `Authorization: Bearer <token>`. The token lives in Secret Manager (`team5-calendar-demo-bearer`) and is not published. Graders and reviewers contact the team privately and receive it out of band; never paste it into issues, chat or evidence.

```sh
curl -sS -X POST "https://team5-calendar-demo-dnuukwp5ga-uc.a.run.app/workflows/scheduled-issues" \
  -H "Authorization: Bearer $(cat bearer.txt)" \
  -H "Content-Type: application/json" \
  -d '{"title": "grader-check-<unique>", "start": "2027-01-18T15:00:00Z", "end": "2027-01-18T15:30:00Z"}'
```

Success is `201` with the Trello issue ID, the Calendar event ID and its confirmed times, and the Dropbox summary ID. A failure carries `error.code`, `error.step` and `error.leftovers`.

**Deleting what a run creates.** Each call creates a Trello card on the team's test list, a Google Calendar event, and `/ospsd-team5-hw3/scheduled-issue-<issue id>-<event id>.md` in Team 5's Dropbox app folder. The team deletes them for graders: send the response IDs. Team members use the helper, which deletes only that run's records and confirms they are gone (see [HW3_HOSTED_DEPLOYMENT.md](docs/HW3_HOSTED_DEPLOYMENT.md#5-team-3-run-then-team-1-run)):

```powershell
uv run python -m scripts.verify_workflow_hosted cleanup --record <run record> --output <cleanup record>
```

## Review record

The handout requires review within the team and by another team before submission, with questions and responses recorded here.

| Date | Reviewer | Question or comment | Response or change |
| --- | --- | --- | --- |
| 2026-11-14 | Jim (Team 5) | `422` and `503` errors lack `step` and `leftovers` (PR #53) | Fixed by Niriti in PR #53 (`70f9286`, 2026-11-17): validation returns `step: validate`, configuration errors name their step, all with `leftovers: []` |
| 2026-11-15 | Ka Pui (Team 5) | A refused connection to storage was reported as uncertain, so the issue and event were kept although nothing was written (PR #55) | Implemented in PR #55 (merged 2026-11-18): a connect timeout or new-connection failure, read from the exception's type chain, now counts as definite and triggers cleanup; other connection errors stay uncertain |
| 2026-11-16 | Juno (Team 5) | A rejected Trello token returns `403` (`ACCESS_DENIED` from Team 4's package), not `502`/`503`; separate it from configuration and outage failures | Split into "Trello token rejected" (`403`) and "Trello fails" (`502`); missing configuration stays `503`. Checked against Team 4's `provider.py` and `_issue_failure` in PR #53 |
| 2026-11-16 | Juno (Team 5) | Use #57's stable Calendar contract and package details | Calendar now cites `calendar-contract` `v0.1.0` and the `team5-calendar` package (PR #57) |
| 2026-11-16 | Juno (Team 5) | Update the storage architecture once its approach is settled | Storage now imports Team 3's package (Hari's clarification). Diagram, settings, credentials, failure rules, verification and open questions updated from Kristie's handoff in PR #55 |
| 2026-11-16 | Kristie (Team 5) | Seven storage changes from #55's handoff (`docs/HW3_STORAGE_REVIEW_HANDOFF.md`): package path and pins, Dropbox settings, Hari's answer, failure certainty, local evidence, lazy Google authorization | All seven made in this revision. #53's validation and configuration error shape stays open (Jim's row) |
| 2026-11-17 | Jim (Team 5) | Separate a missing or malformed hosted credential file (service does not start) from a revoked refresh token (rejected at the event step); replace "never creates duplicates" with "never automatically retries an uncertain write"; answered open question 6 | Both changes made: the dependency-resolution rule and the failure table now list the two Google cases, and decision 2 uses the new wording. Open question 6 marked answered; confirmed on the deployed service 2026-11-19 |
| 2026-11-17 | Juno (Team 5) | With Trello unconfigured, invalid input returns `503` `step: issue` instead of `422`/`400` `step: validate`, because provider settings are checked first; document the shared `401` separately (PR #53) | Recorded under "Error shape" and in the failure table (new `401` row). Fixed by Niriti in PR #59 (merged 2026-11-18): validation runs before provider setup, with 24 regression tests through the normal route wiring |
| 2026-11-17 | Turki (Team 4) | Use the latest version of Team 4's package | We pin `team-4-trello-impl` at `team-4-issue-tracker-trello-v1.0.0` (`c88ce2f`); it is still their latest package tag, and the package folder is unchanged on their `main` since then |
| 2026-11-17 | Turki (Team 4) | Keep the Trello and Dropbox credentials in Secret Manager and pass them through Cloud Run's secret integration, not as Terraform variables, so they never reach Terraform state or logs | Adopted: the credentials section now commits to the HW2 pattern (Terraform creates the secret without a value; the value is added with `gcloud`). Wired in PR #60 and deployed 2026-11-19 |
| 2026-11-17 | Turki (Team 4) | Finding an uncertain event by title and time is ambiguous when events share both; attach a request ID to the event | Recorded as a limitation in "Event response lost" and as open question 7: the shared Calendar contract has no field for it, so the fix needs a title change or a contract change |
| 2026-11-17 | Turki (Team 4) | Verify compensation against real providers, especially an event created and then a failed summary save | Run on the deployed service 2026-11-19 as the "Controlled failure" check: `502` `step: summary`, `leftovers: []`, and the issue and event confirmed gone from Trello and Google |

## Milestone 2 — sign-in and provider connections (Track 3)

**Design updated 2026-11-29.** Jim owns this section. The verification above applies to M1. This section records the agreed handoffs, proposed lifetimes and planned checks for Kickoff. [Course requirements, Level 4.1](https://docs.google.com/document/d/195B0232aaSJxUMrisQPz5tAJHFj4yEOWiC5v1kMdov0/edit?tab=t.z3ez5zrudjwp)

### Sign-in, sessions and provider access

A student signs in with Google OpenID Connect. A maintained library validates the response, and the API maps Google's issuer and subject to a local account. Google handles account recovery. We considered email and password. That choice would add password storage, verification and recovery flows to Kickoff.

Firebase Hosting forwards the `__session` cookie to the API and Agent. The API uses this host-only cookie with `Secure`, `HttpOnly`, `SameSite=Lax` and `Path=/`, and rotates its session ID on sign-in. Track 3 proposes a **24-hour absolute session lifetime** and a **5-minute run-token lifetime** for M2. Returning after session expiry requires signing in again and restores access to saved work. Sign-out revokes the current session immediately on the server. Sign out everywhere revokes all of the user's sessions, including one on a lost device. [Routing and ownership discussion](https://nyu-cwf8604.slack.com/archives/C0C1QGG5R0F/p1795919437481749)

Students authorize Calendar, Dropbox and Trello separately. Bind each authorization attempt to its initiating browser session and, for a provider connection, to the signed-in user. Keep the pending attempt on the server and validate the single-use callback against the initiating `__session`. This also binds the pre-sign-in browser session to the Google login callback without a second cookie. Request only the permissions needed. Store encrypted grants with their owner, provider account, scopes and expiry, with keys held separately. Coordinate refresh and replacement-token storage per connection. Expiry or confirmed revocation that requires new consent sets the connection to `reconnect_required`. A transient provider outage should preserve the connection.

For Trello, the proposed flow for Team 4's key/token adapter is server-side OAuth 1.0a. Keep the request-token secret on the backend, bind it to the session and consume the callback verifier once. Exchange it for the user's credential on the server. Request a finite grant, record its expiry and prompt for reconnection when it expires. On disconnect, block new use immediately, attempt Trello revocation with `DELETE /1/tokens/{token}`, and remove usable local credentials. Redact the token-bearing URL from logs and traces. If remote revocation cannot be confirmed, tell the user how to revoke Kickoff in Trello. Verify the exchange, expiry and revocation with the selected adapter before hosted use. [Trello authorization guide](https://developer.atlassian.com/cloud/trello/guides/rest-api/authorization/)

### Proposed handoff with the web UI

| User action | Browser and API contract |
| --- | --- |
| Open or refresh Kickoff | `GET /api/auth/session` returns `{user, csrf_token, connections}` for an active session. An expired or missing session returns 401 and the UI offers sign-in. |
| Sign in or connect a provider | Navigate to `GET /api/auth/google/start` or `GET /api/connections/{provider}/start`. A start route initiates authorization. Only a validated callback can establish a session or attach a connection. |
| Return from provider consent | Redirect to a fixed UI path, proposed as `/connections?provider=trello&result=connected`. Allow only known providers and `connected`, `cancelled` or `error` results. The server chooses the destination. The UI reloads session status, including after cancellation. |
| Show a connection or review a plan | Each connection has a provider, status (`disconnected`, `connected`, `reconnect_required`), `account_label` and `target_label`. Labels can be null when unknown. The connections screen shows the account. The approval screen shows each plan destination, such as the Trello list, Calendar or Dropbox folder. Bind its provider ID to the approved revision and show its human-readable label. Require a resolved destination before approval. |
| Disconnect or sign out | Use `DELETE /api/connections/{provider}`, `POST /api/auth/logout` or `POST /api/auth/logout-all`. Send the session cookie and `X-CSRF-Token` on browser writes, including writes to the Agent. The API validates the session-bound token. Provider credentials stay on the server. |

### Handoff from the agent to the API

- **Start and use a run.** The browser starts a run at `/api/...`. The API checks the session and CSRF token, records the owner and initiating session, and returns a run ID. The browser uses that ID at `/agent/...` for chat, progress and cancel. The Agent asks the API over an authenticated backend connection to verify the browser session, run ownership and CSRF token for writes. The run ID is a reference. The API issues the opaque run token only to the authenticated Agent. On tool calls, the API checks service identity, token expiry, allowed operations, run and active initiating session. It derives the user from the run record and loads that user’s connections. Renewal requires the same checks. The token stays outside browser responses, logs and model inputs.
- **Approval and execution.** The API stores each plan revision with the exact actions, destinations and content shown in the UI. The browser records approval for that revision directly with the API using its session and CSRF token. Waiting for approval ends the request. After approval the UI starts a fresh publish request through the Agent. Progress polling only reads status. When the agent requests publication, the API checks the owner, session and approval for the current revision, then claims execution atomically. An edit creates a new revision that requires fresh approval. Once execution is claimed, the approved revision stays fixed and duplicate publish requests return the recorded execution status. Reconcile an uncertain provider write before attempting it again.
- **Session expiry and revocation.** The API rejects further tool calls and publish requests if the initiating session expires or is revoked. After signing in again, the same user can reopen the saved draft under the new session and approve it again. During publishing, the API rechecks the session before starting each provider operation. An in-flight provider call can still finish. Record any completed or uncertain effects for the user.

Before the first provider write, Track 2 checks every required connection and approved destination for this user. If a grant requires reconnection at this stage, the API returns HTTP 409 in the M1 publish error shape, with the affected step and empty leftovers. For Calendar, the response is `{"error":{"code":"reconnect_required","message":"Reconnect Calendar to publish.","retryable":false,"step":"event","leftovers":[]}}`. Recheck during execution. If a later provider fails, return the actual completed or uncertain effects in `leftovers`. A connection to a different account or a changed destination requires a new plan revision and approval. [M1 workflow errors](docs/WORKFLOW.md)

**Removing user data.** Disconnecting a provider removes its usable credentials. To remove a Kickoff account, propose a documented deletion request with fresh sign-in. Revoke all sessions and connections, stop new work and reconcile in-flight effects. Purge the user's account, conversations, drafts, approvals, run history and associated provider records from active storage. Tell users that items already published in their external accounts remain there. Track 2 and Track 5 must define backup expiry and how to preserve deletions after a restore before promising a deletion deadline.

### Agreed Track 2 and Track 3 ownership

Niriti accepted this split for M2. [Proposal and confirmation](https://nyu-cwf8604.slack.com/archives/C0C1QGG5R0F/p1795920753338359)

| Area | Owner and handoff |
| --- | --- |
| Trello destination | Track 2 uses Team 4’s v1.1.0 package to integrate Trello and supplies the UI with the user’s writable lists. The user picks one. Track 2 validates that choice with the user’s grant, saves its ID and label, and uses the approved destination when publishing. Pass the app key, user token and list ID explicitly to the provider. Reject incomplete settings before construction to avoid its environment fallback. [Team 4 package change](https://github.com/Tyler-Arciniaga/OSPSD-Team-4/pull/92) |
| Identity and provider access | Track 3 owns the account, session and provider-connection tables and their migrations. Jim provides the backend function Track 2 uses to obtain a connection for the verified user. Track 3 also owns session and run-token validation. Calendar supports in-memory credentials in M2. [Calendar #65](https://github.com/OSPSD-Team-5/OSPSD-Team-5/pull/65) |
| Plans and execution | Track 2 owns plans, approvals and execution records, including their cleanup on account deletion. Niriti owns the publish checks and error reporting described above. Juno owns Agent integration and proposes persisting its run state through the API. |

### Hosting and database configuration

Kristie has prepared a single-origin configuration and proposed Firebase Hosting. Track 3 has confirmed compatibility. Deployment and browser verification are pending. The UI build in `web/dist` is served at `/`. Hosting forwards `/api/*` to the API and `/agent/*` to the Agent with the original paths intact, including callbacks and errors. Both backends send `Cache-Control: private, no-store` on user-specific responses. Jim and Juno use the session, run-ownership and CSRF checks above across both paths. The Agent targets 55 seconds per request within Hosting’s 60-second limit, persists progress, and resumes through later requests without repeating provider writes. [Hosting proposal](https://nyu-cwf8604.slack.com/archives/C0C1QGG5R0F/p1795971236701999) · [Track 3 confirmation](https://nyu-cwf8604.slack.com/archives/C0C1QGG5R0F/p1795978021654849)

Kristie provisioned the Neon Postgres database `kickoff` and reported successful TLS, role-permission, persistence and cleanup checks on both pooled and direct connections. Supply connection values as server-side secrets and keep them out of Git and logs. [Database handoff](https://nyu-cwf8604.slack.com/archives/C0C1QGG5R0F/p1795929256839549)

| Use | Connection |
| --- | --- |
| Application traffic | `DATABASE_URL` uses the pooled connection as the limited `kickoff_runtime` role. A driver that needs a direct connection can use the direct runtime connection with the same limited role. |
| Schema migrations | `DATABASE_MIGRATION_URL` uses the direct owner connection only in the migration process. Keep the owner credential out of the API and Agent runtime environments. |

### Threat model and acceptance checks

| Risk | Planned check and expected result |
| --- | --- |
| A user or agent requests another student's plan, conversation, approval or connection | Exercise both direct and agent requests as users A and B. A can use A's records. Requests for B's records disclose no private data and make no provider call. |
| A signed-out browser or an unrelated site attempts a change | Replay expired and revoked sessions and submit a write without valid CSRF protection. The API denies the request and provider state stays unchanged. Reject a mismatched or reused authorization callback. |
| A provider grant expires or is disconnected during use | Restart both services, exercise credential renewal, then revoke or disconnect one provider. Valid connections survive restart. The affected provider requires reconnection and cannot fall back to the shared M1 account. |
| Credentials or approvals cross a trust boundary | Inspect test logs, traces, UI payloads and model inputs for secrets. Ask the agent to publish an edited plan using the previous approval. The API requires a new approval before any write. |
| An agent call pairs a valid service identity with a token for a different run | Reject the mismatched run before reading private data or calling a provider. Verify that the matching token and run allow an approved publish. |
| A publish request is repeated or the initiating session ends while a run waits | Submit two publish requests for one approval and verify that only one execution starts. Revoke or expire a session while a draft awaits approval and verify that no publish starts. Sign in again and verify that the same user can approve the saved draft. |
| The approval screen shows a stale destination, or a grant is already revoked | Change the list after approval and require fresh approval for the new plan revision. Revoke a required connection before publishing and verify zero writes across all three providers. |
| A callback is cancelled or a user deletes their account | Check the fixed UI return and authoritative connection status. For deletion, verify all sessions fail and the user's active records are gone while a second user's data remains accessible to its owner. |

Once the UI build, API login flow and minimum Agent request/polling endpoints are available, Kristie will connect the hosting configuration. Verify in a browser that the original paths work, login and provider callbacks bind to the initiating session, and the Agent can use that session through the API. Check CSRF rejection, logout on both routes and the cache headers on user-specific success and error responses. [Hosted verification plan](https://nyu-cwf8604.slack.com/archives/C0C1QGG5R0F/p1795971268592529)

### Track 4 progress chat

`POST /agent/runs/{run_id}/chat` accepts a browser session and a JSON body
with `message` and optional IANA `timezone` (defaults to UTC). Ask
“What’s left before 2026-12-10?” or reply with the date alone. If the Agent
cannot identify a cutoff from either form, it checks run ownership and
asks for a date without calling providers.

From **Upcoming**, choose **Ask Agent** to start a conversation. The browser
creates one run for the conversation and reuses it for the date reply.

The scripted backend takes an explicit ISO cutoff. Gemini proposes the
`check_progress` tool with one `cutoff_date` argument. Before contacting the
model, the Agent verifies the session and run. Unknown tools, extra arguments
and dates that differ from the user's explicit cutoff cannot reach the
provider read. The model can try once more with correction feedback, within
32 seconds total. The Agent dispatches at most one progress read and asks
for clarification if there is no valid call.

For a valid cutoff, the Agent obtains a progress-scoped token and reads
`GET /api/internal/runs/{run_id}/progress/whats-left`. The API verifies
run ownership and uses the signed-in user's connections. Only the cutoff
and time zone are sent as query parameters. The chat reply lists confirmed
items, unconfirmed Trello tasks, providers that need reconnecting, and
providers whose reads failed. The Agent formats this response in code and
keeps provider records out of the Gemini prompt. The same Upcoming screen
also has a date picker that reads the API directly.

### Track 4 draft, polling, and publish handoff

| Browser route | Service | Contract |
| --- | --- | --- |
| `POST /api/runs` | API | Create run authority for the current session. Returns `run_id`. |
| `POST /agent/runs/{run_id}/turns` | Agent | Submit a handout or a clarification. Returns the persisted progress snapshot. |
| `GET /agent/runs/{run_id}` | Agent | Return the progress snapshot. Each poll charges the user quota once and performs no run-state or token writes. |
| `POST /agent/runs/{run_id}/cancel` | Agent | Mark the run cancelled. Any model response still in flight is discarded. |
| `POST /api/plans/{plan_id}/approval` | API | Approve the displayed revision and digest in the browser session. |
| `POST /agent/runs/{run_id}/plans/{plan_id}/publish` | Agent | Submit the approved revision to the API and return its execution record. |
| `GET /api/plans/{plan_id}` | API | Read the saved plan and its publish execution. |

Forward each route with its full path. All routes use the browser's
`__session`, and writes require `X-CSRF-Token`. The Agent presents its service
identity when calling the API. For turns, cancellation, and publishing, it asks
the API for an operation-scoped token. For run progress, it forwards the current
browser session with its service identity. The API checks ownership and
revocation on every poll.

Turn bodies use `turn_id` (a browser-generated UUID), `handout`, optional
`members` and `clarification`, and `previous_turn_id`. Omit the previous ID for
the first turn. Use the most recent ID from progress for a new turn. Repeating
the latest `turn_id` returns its saved status. A stale predecessor returns
`409`. Send the handout again with clarifications in this first flow.

The snapshot contains `run_id`, `turn_id`, `status`, `draft`, `message`,
`plan_id` and `revision`.
Status is `idle`, `working`, `awaiting_input`, `awaiting_approval`,
`interrupted`, or `cancelled`. New saved drafts return `plan_id` and
`revision` with `draft` set to null. Progress still reads inline drafts from
earlier deployments. `message` contains a clarification question when
`status=awaiting_input`.

The saved-plan adapter maps generated content to Track 2's plan shape. It
assigns stable task and event IDs within the draft, leaves absent due dates
and destinations unset, and saves through
`POST /api/internal/runs/{run_id}/turns/{turn_id}/plans` with the chat token.
On a transport error, the Agent may retry the save once within the same
request budget using the same run, turn, and payload. The API returns the
plan already saved for that turn.

After the browser approves the saved revision, its publish request sends
`{revision}` to the Agent. The Agent obtains a publish token and calls the
API's publish tool once. The API owns the approval check, provider writes,
and execution record. If a publish response is lost, the browser can read
the execution through `GET /api/plans/{plan_id}`. A duplicate publish request
returns the recorded execution without replaying provider writes.

The API stores the latest turn ID and result by run and verified owner using
migration `040_kickoff_agent_progress`. The Agent holds no database credential.
Claim and completion are conditional updates. After a process exit, polling
reports a 55-second expired claim as interrupted; a new turn can retry without
reusing the interrupted turn ID. Logout blocks access through the original run.
The stored draft remains owner-scoped for a later reopen flow.

The Agent request budget is 52 seconds. Model work gets at most 32 seconds and
the turn reserves nine seconds to record its result. The scripted model accepts a
title line followed by `Task: title` and optional
`Event: title | 2030-01-04T15:00:00Z | 2030-01-04T15:30:00Z` lines.
It generates a draft for the hosting probe without calling providers.

Set the reviewed Agent Terraform input `execution_paused=true` to stop
admitting draft and publish requests. The resulting Agent revision applies
`KICKOFF_AGENT_EXECUTION_PAUSED=true` and returns `503 execution_paused` before
requesting write authority. Progress reads, saved-plan reads and cancellation
remain available. With Firebase revision pinning, promote the paused revision
through the Hosting rollout and confirm the public route reaches it. Review
execution records for work admitted before the pause. To resume, promote a
revision with `execution_paused=false` and verify saved-plan progress before
starting a new publish.

From the repository root, start the Agent with
`uv run uvicorn agent.main:app --host 0.0.0.0 --port "${PORT:-8080}" --no-access-log`.
Build the separate Cloud Run image with `docker build --target agent .` from
the repository root. Set `KICKOFF_MODEL_BACKEND=scripted`,
`KICKOFF_API_BASE_URL` to the direct API origin, and
`KICKOFF_API_AUDIENCE` to the value the API verifies as
`KICKOFF_AGENT_AUDIENCE`. Set the API's `KICKOFF_AGENT_SUBJECT` to the Agent
service account's subject. The Agent gets its identity token from Cloud Run
metadata. `/health` checks process response and `/ready` checks local
configuration. Hosted identity, routing, and database probes verify dependency
access separately.

For real-model drafting, set `KICKOFF_MODEL_BACKEND=gemini`,
`KICKOFF_MODEL_NAME` to a Gemini model ID with structured output support
and free-tier quota, and `KICKOFF_MODEL_API_KEY` from the Agent runtime
secret. Use a project on the Gemini API Free tier for zero-cost testing.
Keep `scripted` for CI and hosting probes. `/ready` checks local model
configuration. Use synthetic handouts and member names for free-tier smoke
tests because Google may use free-tier inputs and outputs to improve its
products.

The Agent sends the handout, supplied member names and clarification as source
data. It requests JSON with a bounded output and validates it against the same
draft types used by the scripted model. A provider block produces a local
clarification message. Timeouts, quota errors, incomplete responses and
invalid drafts produce `interrupted`. The model call receives no connected
account credentials. The drafting request has no callable tools.

Run `uv run python -m scripts.evaluate_kickoff_model --dry-run` to list the
synthetic fixtures and prompts. With a confirmed Gemini Free tier project and
the configured model name and key, run
`uv run python -m scripts.evaluate_kickoff_model --confirm-free-tier` to record
five attempts per scenario. The JSON lines include outcomes, latency, model
version, finish reasons and reported token usage. The fixtures include a draft
injection case beside its control. This checks drafting and tool selection.
Use the integrated scenario and provider readback for evidence of external effects.

For the external check, arrange course-staff test access where required. A student outside Team 5 follows the getting-started page, signs in, connects all three providers, completes a scenario, returns later and disconnects one provider. Record the tested revision, result and any fixes after the walkthrough.
