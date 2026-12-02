# Kickoff infrastructure and operational readiness (Track 5)

Owner: Kristie Lee (Member 4 / Track 5). Prepared with Codex assistance.

Status: proposal for team review, November 28, 2026. This document extends
[DESIGN.md](../DESIGN.md) for M2 infrastructure. It does not claim team approval,
provisioned resources, completed experiments, or launch readiness. Track 3's
[PR #66](https://github.com/OSPSD-Team-5/OSPSD-Team-5/pull/66) is still a design
proposal; conflicting handoffs must be resolved before implementation.

## Baseline and boundaries

The starting revision is M2 `cd9d509`, including merged Calendar PR #65.
Per-user in-memory Calendar credentials and `list_upcoming` are available;
the product still needs authentication and per-user execution wiring.
The existing deployment workflow excludes M2 and deploys one Calendar API.
Its Cloud Run limits are one instance, concurrency one and a 90-second timeout.
These are inherited settings, not Kickoff capacity commitments.

Reuse image-digest deployment, GitHub OIDC, pinned Secret Manager references,
sanitized telemetry and verified-release recovery. Keep M1 evidence historical
to its recorded revision and preserve the submitted M1 branch. Do not replace
its shared test credentials with a multi-user fallback.

| Area | Owner and boundary |
| --- | --- |
| Hosting, IAM, CI/CD, DB environment, dashboards, load/recovery tooling | Kristie; coordinate schema and application contracts with their owners |
| DB schema, migrations, fixed workflows, approvals and atomic execution | Niriti (Track 2); provides migration command and compatibility rules |
| Sessions, OAuth, encryption, grant renewal/revocation, run-token checks | Jim (Track 3); supplies secret requirements and safe callback/session contracts |
| Agent loop, tools, run state, budgets, cancellation and execution-stop behavior | Juno (Track 4); supplies runtime, health and telemetry contracts |
| UI build, client, safe rendering, getting-started and product/design assembly | Ka Pui (Track 1); supplies build output and required browser routes |

Kristie drafts her own tracker issues, not other tracks' implementation plans.
The product brief remains Track 1's coordinated document. Other tracks own
their feature, security and model evaluations; readiness links their evidence.

## Proposed architecture and alternatives

```mermaid
flowchart LR
    B[Browser: React UI] --> E[One HTTPS origin and path routing]
    E --> U[Static UI assets]
    E --> A[Stateless API service]
    E --> G[Separate Agent Cloud Run service]
    G -->|Service identity plus scoped user/run authority| A
    G --> M[Model API]
    A --> D[(Persistent Postgres)]
    A --> V[Calendar / Dropbox / Trello packages]
    V --> P[User-authorized providers]
    S[Secret Manager] --> A
    S --> G
```

**Origin working handoff:** Juno and Jim agreed to expose UI, API and agent interaction through one HTTPS
origin, with distinct routed paths. The browser's natural-language requests
reach the agent service; fixed operations and approval recording reach the API.
The routing layer forwards requests, not approval or business decisions. The
API starts runs under `/api/*`; chat/progress/cancel reach `/agent/*`. Jim owns
session/run/CSRF verification and backend-only run-token issuance. These are
working contracts reflected in updated PR #66, not completed auth/routing code.
Exact endpoints, hosting mechanism and callback URLs still need implementation
and coordinated browser testing.

Compare a hosting-layer reverse proxy with serving the UI and an agent proxy
from the API origin. The former separates deployment but adds routing setup;
the latter reduces hosting components but adds proxy code and timeout concerns.
Independent public UI/API/agent origins are another option, requiring an
explicit browser session and CSRF design. Prefer one origin for the first
release, subject to Jim, Juno and Ka Pui's review and an assumption experiment.
Firebase Hosting is now the prepared candidate; it is not deployed or team-approved.
[Hosting preparation and handoff](HW3_HOSTING.md) records its `__session` cookie
and 60-second request constraints, pending Jim/Juno confirmation, and the required
real UI/backend/browser checks. The private Agent foundation remains unchanged.

**Persistence environment decision:** Kristie selected Neon managed Postgres;
Supabase remains an alternative. [Windows setup and checks](HW3_POSTGRES_SETUP.md)
document the decision and operator steps. Provisioning and live checks are pending;
account access, actual limits and restore options must be recorded during setup.
Niriti owns schema/migrations; Kristie owns
environment setup and recovery tooling; Jim owns encrypted credential records.
Use TLS, bounded pools and separately authorized migration/backup access.
Budget total connections across all API/agent instances plus operator headroom.
Agent state persists through API operations unless the team explicitly agrees
to narrower direct DB access; do not give every service the DB owner role.
SQLite is a development alternative, not the default durable store on Cloud Run.

**Execution handoff:** Juno and Jim confirmed separate API/agent deployments,
request-bound execution, polling and Agent state persisted through the API.
The API starts a run; browser chat/progress/cancel reach the Agent, which asks
the API to verify session/run/CSRF and obtain backend-only run authority.
[Agent infrastructure](HW3_AGENT_INFRA.md) implements the deployment foundation;
the real entrypoint, auth functions and public routing remain to be implemented.
An agent
timeout or service restart must not silently replay provider writes. A shared
service identity proves a service, not the acting user; the API checks both
service identity and current user/run authority before protected operations.

## One scenario across the boundaries

For Kickoff's proposed handout-to-plan scenario, the UI authenticates the student
and submits the handout through a documented backend route. The agent obtains
authorized context through the API, drafts a plan and persists it through the
agreed state interface. The UI shows the exact revision, content and destinations.
Approval is recorded by the API for that user and revision. Publication claims
that revision atomically and uses only the user's connected providers.
The API checks actual effects and records completed, failed and uncertain steps.
Progress and final references return to the UI. The model never receives grants.
Handout parsing, plan fields and provider support are product/API contracts,
not infrastructure promises; task owners/due dates require capability checks.

On expiry or disconnection, new unauthorized work stops and the UI requests
reconnection. In-flight writes may still finish. On restart, durable state must
preserve pending approvals without granting them and preserve execution outcomes
without blind replay. Jim, Niriti and Juno implement these rules; Track 5 tests
the integrated release and documents operational recovery.

## Secrets, rollout and recovery

- Keep app secrets, DB credentials, model keys and credential-encryption keys in
  protected secret configuration, with per-service access. Terraform may manage
  secret containers/references, not plaintext values or populated token records.
  Provider user grants are encrypted in the DB by Track 3, not global env values.
- Record API/agent images, UI artifact, schema version, model/prompt configuration
  and secret-version references in a release manifest. Do not record secret values.
- Adapt M2 deployment guards and service scope together; do not merely add M2 to
  an allowlist while retaining a single-service smoke test. Niriti supplies a
  controlled migration step; release recovery must consider schema compatibility.
- Initially admit the team, then an external verifier, then the launch cohort
  after measured acceptance checks. Define an owner and observation window before
  expansion. No timer alone marks a release healthy.
- Juno/Niriti provide application controls to stop new execution/risky writes;
  Track 5 documents and tests them. Cancellation and code rollback do not undo
  provider writes. Preserve references for reconciliation of partial outcomes.
- Restore backups only into a disposable DB during drills. Check ownership,
  pending approvals and execution records as well as row counts. Keep encryption
  keys recoverable separately; a DB backup alone cannot restore encrypted grants.
  Restoring stale sessions/approvals must not revive revoked authority or replay
  writes; the auth/API owners define revalidation before restored data is served.

## Operational threat model

| Protected resource / attacker action | Rule and enforcement owner | Acceptance check |
| --- | --- | --- |
| Browser session: forged cross-site write or OAuth callback | Jim validates session, CSRF and callback binding; Kristie supplies agreed HTTPS routing | Valid request succeeds; forged write/callback is denied without provider effects |
| Provider data: agent presents a service identity with another user's run | Jim/Niriti check run owner, session and exact approval at API execution; IAM alone is insufficient | Matching authority works; substituted run/user cannot read or change another user's records |
| Grants: container or model tries to obtain unrelated secrets | Per-service secret IAM (Kristie), encrypted grants and prompt redaction (Jim/Juno) | Allowed secret access works; unrelated access denied; logs/model payloads contain no grants |
| Availability/cost: repeated submissions exhaust model quota or DB pools | Admission and budgets (API/agent owners), bounded deployment/pools and alerts (Kristie) | Declared load completes; overload is bounded and visible; user data/approvals remain isolated |
| Durable state: restart, duplicate publish or stale restored approval | Atomic execution/reconciliation (Niriti), revocation (Jim), resumable loop (Juno) | Restart/restore cannot execute unapproved or completed actions again; valid fresh approval works |
| Release/data: bad deployment or operator restores wrong environment | Identifiable artifacts, scoped state and disposable recovery target (Kristie) | Restore intended release/backup, verify data and readiness; external effects remain accurately reported |

## Verification and handoffs before implementation

No acceptance target is marked passed here. Workload, numeric targets and budget
must be chosen with the team and justified; handout examples are not promises.
Separate API latency, agent time to useful feedback, task completion excluding
human approval wait, correctness, deliberate rejection, provider/model usage and
cost. Record sample sizes and do not infer production p99 from a few runs.
Reuse the existing dashboard/alerts where appropriate, extending them for runs.

| Decision needed | Confirm with | Needed before |
| --- | --- | --- |
| Single-origin topology, route ownership, cookie/CSRF and exact callback URLs | Jim, Ka Pui, Juno | Origin experiment, OAuth registration and web routing |
| Existing DB constraints, app driver/pool mode, schema/migration command and key recovery | Niriti, Jim | App/deployment integration; initial managed DB setup may proceed independently |
| Agent entrypoint, port, health, env/secret names, execution lifetime and session verification | Juno, Jim | Agent build/deploy definition |
| UI build output and API/agent OpenAPI routes | Ka Pui, Niriti, Juno | Hosting and client/deploy smoke |
| One or two risky assumptions and promised scenario capabilities | Product/API owners and Kristie | Running scoped assumption experiments |
| Load limits, metrics, execution-stop control and rollout/recovery owners | All track owners | Integrated load tests and recovery rehearsal |

Request these decisions at the first Track 5 review; unresolved answers block the
dependent implementation, not independent planning. Record actual reviewers and
decisions after responses. Do not list proposed owners as having approved this.
Track 5 drafts and completion checks are in [HW3_TRACK5_WORK_ITEMS.md](HW3_TRACK5_WORK_ITEMS.md).
The final readiness record must link measured load/failure results, a tested
alert, an independently operated runbook, release recovery and DB restoration.
