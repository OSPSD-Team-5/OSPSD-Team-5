# Kickoff capacity and workload plan

Owner: Kristie, Track 5. Prepared with Codex assistance, November 29, 2026.
Status: proposed planning inputs, not team-approved targets or measured capacity.
No load traffic, provider writes or configuration changes were performed here.

## Scope and current constraints

S1: handout -> saved draft -> exact revision approval -> publish tasks, Calendar
items and Dropbox documents. S2: authorized "what is left before this date?"
using canonical Kickoff state plus bounded provider reads. Correctness and user
isolation take precedence over throughput. Read-only S2 must not publish anything.

The prepared Agent service definition limits the service to one instance and
two concurrent requests, with a 55-second Cloud Run timeout. The merged #73
application budget is 52 seconds. The prepared M2 API has one maximum instance
and four concurrent requests. Firebase adds a 60-second outer timeout. These
are configured bounds, not measured capacity; foundations are provisioned but
no M2 service or Hosting backend integration is claimed deployed.

The initial Postgres planning envelope is one API instance, four app connections
per instance and two direct operator/migration connections. Track 3 currently
uses NullPool; HTTP concurrency four does not enforce a four-connection ceiling. Agent state goes through the API,
so its proposed direct DB connection budget is zero. Jim/Niriti still need to
confirm driver/pool behavior; actual Neon plan limits and account headroom must
be recorded before any load is admitted.

## Initial workload and arithmetic

Use disposable data in approved test destinations and two separately authenticated
test users with distinguishable destination labels. Never load-test classmate
accounts, M1 global grants, or another team's service without permission.

| Planning input | Initial assumption | What must be checked |
| --- | --- | --- |
| Evaluation window | 10 minutes, 6 runs: 3 S1 + 3 S2 | Team agrees scope and time |
| Arrival rate | 6 / 600 = 0.01 runs/second | Measured service time and admission |
| S1 output | 3 Trello tasks, 2 Calendar items, 2 Dropbox files | Product/API supports this fixture |
| Agent requests per run | At most 2 model-bearing requests for the estimate | Actual tool/loop call graph |
| Model calls | At most 2 per run, 12 across the window | Juno enforces a real call limit |
| Model tokens per call | At most 2,000 input + 1,000 output, including context/tools | Model tokenizer/context accounting |
| Token envelope | 12 x 3,000 = 36,000 total tokens | Stop if actual counts exceed the envelope |
| Polling | Every 5 seconds, at most 24 polls per run | UI/Agent supports bounded polling |
| Poll-request envelope | 6 x 24 = 144 HTTP polls over the window | Plus start/approval/auth/tool requests |

These are test ceilings, not a forecast of actual student demand. Begin with one
run at a time. A run waiting for human approval must not retain an active Agent
request or checked-out DB connection. Approval time is measured separately.
The run count above does not promise every run finishes in the window: stop
arrivals at the deadline and record unfinished work accurately.

For S1's seven generated resources, the planned create/readback/delete/absence
check is 7 x 4 = 28 logical provider operations. Three S1 runs therefore require
84 logical operations. S2 has one bounded read per vertical, or 3 x 3 = 9 logical
operations for three runs: **93 total**, including readback and cleanup, excluding
initial handout upload if separate, OAuth refresh, pagination, retries and SDK
internal calls. Count these separately; a logical call is not a provider quota
unit. The first live canary is only one S1 + one S2, or 31 planned logical calls.

If the actual scenario produces different resource counts, recalculate before
running: `S1 calls = 4 x (tasks + calendar items + documents)`. Count rejected or
uncertain writes and their reconciliation too; do not hide them from demand.

For request concurrency, estimate `L = request arrivals/second x mean service
seconds`. As an illustration, two Agent requests per run at this arrival rate
and 20 seconds each give `L = 0.02 x 20 = 0.4` concurrent requests on average.
20 seconds is an unmeasured example, not a prediction. Polling, tool/API requests,
bursts and service-time variance add demand; an average below one does not prove
the configured Agent can meet deadlines. Measure before changing instance limits.

For DB clients: `API max instances x pool max + direct Agent connections +
operator/migration headroom`. The proposed initial budget is `1 x 4 + 0 + 2 = 6`.
Count all processes, old/new revisions during rollout, other apps and verifier
connections. Pooler clients and underlying Postgres server connections are
different limits; verify both rather than comparing six blindly to a pooled URL's
advertised capacity. No DB connection should span a model/provider wait.

## Test sequence and safety ceilings

| Phase | Traffic | Exit condition |
| --- | --- | --- |
| Offline rehearsal | Scripted model and fake providers; two user fixtures | Deterministic assertions, no external effects |
| Hosted canary | One S1 then one S2, sequential, real approved test destinations | All readback, ownership and cleanup checks pass |
| Steady trial | Proposed 6-run window, one active run at a time initially | Record latency, completion, cost and effects |
| Controlled overlap | Two users, at most two simultaneous starts, scripted model/fake writes first | Overload is bounded and authority remains isolated |
| Failure trial | One run at a time; selected fake dependency faults first | No blind replay, accurate partial state, cleanup/reconciliation |

Do not run a burst against real providers or a paid model until the canary is
measured and the team explicitly authorizes the increased live ceiling. Health
checks alone do not authorize testing. Do not increase Cloud Run or DB limits
automatically to make a test pass. Scheduling, rate ceilings and duration must
be explicit harness options, never unbounded loops.

Propose a **USD 1 incremental model-spend cap per live session**, subject to the
project owner's approval; it is not an estimate or a cloud-wide hard budget.
Before real model calls, record the actual model and current input/output prices,
compute the token-envelope cost, include documented extra charges, and select a
lower ceiling if needed. No model/provider is chosen or priced by this document.
If token/cost accounting or admission controls are unavailable, use scripted
mode; do not run paid load. Cloud/DB costs are separate and must be checked too.

Stop new submissions on any cross-user access, unapproved/duplicate effect,
unexpected destination, uncertain write, missed cleanup, exceeded agreed
call/token/spend ceiling or repeated deadline failures. Capture sanitized run
references, inspect in-flight effects and reconcile before retrying. Stopping
arrivals does not cancel an already accepted provider operation.

## Proposed measurements and acceptance criteria

All targets below require owner review; none is already achieved.

| Signal | Proposed initial criterion | Measurement |
| --- | --- | --- |
| API fixed operations | Each completes within 2 seconds in the canary | Client elapsed time, separate cold start/refresh |
| Agent acknowledgement/progress | Visible response/progress within 2 seconds when supported | Browser/client timing, not just backend logs |
| Agent bounded request | Normal test request within 45 seconds; application ends by 55 | All outcomes, including rejection/timeout |
| S1 correctness | Every approved task/item/file matches the approved revision and destinations | Independent readback, counts and content |
| S2 correctness | Matches the canonical test fixture and declares incomplete provider coverage | Due/owner/completion state from Kickoff |
| Isolation/approval | Zero cross-user reads/writes and zero unapproved or duplicate effects | Negative cases plus provider readback |
| Cleanup | Every test resource absent or explicitly reconciled before another live run | Provider readback and retained references |

With only three runs per scenario, report each sample, counts, median and maximum;
do not claim meaningful p95/p99 or a production availability SLO. Separate API
latency, draft time, human approval wait, publish time, polling lag, rejection and
cleanup. Count logical/actual provider calls, model input/output tokens, cost,
timeouts, active/queued work, DB pool usage/wait and instance/revision changes.
Expected deliberate rejections are not successful tasks or unexpected errors.

S2's Trello reads expose id/title with bounded listing and no native completion,
assignee or due-date fields. Do not infer a complete backlog from that list.
Calendar `list_upcoming` is an implementation extension. Retain these capability
limitations from the existing probe in any evaluation claim.

## Harness requirements and remaining handoffs

T5-08 is **not complete** after this document. Once real contracts exist, Kristie
must connect a repeatable harness with explicit duration/rate/call limits,
per-user session/CSRF contexts, exact-revision approval, progress polling,
sanitized output and readback/cleanup. Do not invent API paths or a second auth
implementation just to run now. Actual measured results belong to T5-10.

Required scenarios: successful S1/S2; user B cannot inspect/publish user A's run;
missing/forged CSRF; changed revision after approval; duplicate publish/retry;
cancel before publication; cancel/timeout during an uncertain write; expired or
revoked provider grant; provider rate limit/unavailable; model timeout; restart
after a partial publish. Inject faults through reviewed test seams, not by
disabling another team's service or exposing an arbitrary fault endpoint.

| Handoff | Owner | Needed before |
| --- | --- | --- |
| Test fixture/output scope, UI progress and polling behavior | Ka Pui + Niriti | Final fixture and browser timing |
| Session/CSRF setup for two users; supported negative tests | Jim | Authenticated harness |
| Routes, approval/retry semantics, migration/pool configuration | Niriti + Jim | Execution and DB budget checks |
| Model limits/accounting, bounded requests, cancellation/fault seams | Juno | Agent and paid/failure tests |
| Test account/destination authorization, session spending cap and time | Team/project owner | Any live load |
| Actual quotas, instance/pool settings and telemetry | Kristie with application owners | Increase beyond canary |

These details can be collected as implementation lands; this planning commit
does not require new infrastructure setup or running traffic now. Team review
must turn proposed targets/ceilings into an agreed test scope before execution.


## Implemented bounded progress-read harness (December 1)

`scripts/verify_kickoff_workload.py` uses the merged #73 route
`GET /agent/runs/{run_id}`. It accepts two **existing** independently owned runs
and prompts for each browser's `__session` value without echoing it. It never
creates a run, publishes a plan, cancels work or calls a model/provider directly.
GET requests may still refresh session state and consume per-user rate limits.

Before execution, verify the deployed candidate SHA separately, authenticate two
different accounts in separate browser profiles, and create one disposable run
per account through the supported app flow. Different cookies alone do not
prove different users. Do not submit real student handouts for this probe.
If login/run creation is not yet available, stop at offline preparation.

The probe first checks B cannot read A and A cannot read B (404), then anonymous
reads are rejected (401). It then polls each owner's run sequentially. It requires
private/no-store JSON and validates successful progress against the real shared
RunProgress model and requested run ID. Any unexpected result or transport error
stops new requests; no redirect or automatic retry is allowed. Partial reports
remain marked interrupted if the operator stops execution.

Defaults: two rounds per user, one active request, five seconds between rounds,
eight requests maximum. Options enforce 1-24 rounds, 5-20 second spacing and a
600-second submission deadline. A request already in flight may take its bounded
ten-second transport timeout beyond that submission deadline. The maximum is
52 requests, not permission to load test a deployment. Agree the time and ceiling
with the operators before execution.

Offline preparation (no credentials or network required):

```powershell
uv run --no-sync python -m scripts.verify_kickoff_workload --origin https://ospsd-team5.web.app --commit <full-reviewed-40-character-SHA>
```

After deployment, login and the two existing runs are ready:

```powershell
$workloadEvidence = 'docs/evidence/HW3_PROGRESS_READS_' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.json'
uv run --no-sync python -m scripts.verify_kickoff_workload --origin https://ospsd-team5.web.app --commit <full-deployed-40-character-SHA> --run-a <user-A-run-UUID> --run-b <user-B-run-UUID> --execute --output $workloadEvidence
$LASTEXITCODE
```

Replace angle-bracket placeholders; do not paste them literally. Supply only each
cookie's value at the hidden prompt, not `__session=` or the entire Cookie header.
Do not send these cookie values, screenshots or browser exports to chat or Git.
The output parent directory must exist; an existing evidence file is never overwritten.

Evidence contains check labels, HTTP statuses, elapsed times, aggregate median/max,
limits, origin and caller-supplied candidate SHA. It excludes cookies, run IDs,
response bodies and raw exceptions. A pass proves only the bounded authenticated
progress-read checks: it is **not** S1/S2 correctness, publish/approval safety,
real provider cleanup, browser OAuth, recovery, paid-model accounting or a measured
capacity claim. Offline MockTransport tests do not establish hosted authentication.

Remaining T5-08/T5-10: wire real saved-plan approval/publication and S2 contracts
once integrated; add reviewed failure/recovery seams, provider readback/cleanup and
model accounting; then measure the agreed canary and workload. Existing application
unit tests cover selected auth/cancel/retry cases separately; this harness does not
substitute their fakes for live evidence.
