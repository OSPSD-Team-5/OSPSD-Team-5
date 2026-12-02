# Track 5 work-item drafts

Owner: Kristie Lee (Member 4 / Track 5). Prepared with Codex assistance.

These are local drafts for GitHub Issues, not posted issues or an existing
Project board. Replace local IDs with real issue links when posted. Each issue
needs teammate review and a linked PR before closure. No experiment or release
has passed merely because its completion check appears below.
Design and approval dependencies: [HW3_TRACK5_DESIGN.md](HW3_TRACK5_DESIGN.md).
All work targets M2, due December 2 before class; this sequence is not a claim
that every dependent task can start immediately. Agree owners/dates with the team.

Scenario references pending the Product Brief's final IDs:
S1 = handout to reviewed, approved plan across three verticals;
S2 = authorized "what is left before X?" read;
R = safe launch, interruption and recovery of those scenarios.

## T5-01: Review infrastructure design and ownership

- Supports S1, S2, R; owner Kristie. This documentation commit is the proposal.
- Ask Jim, Ka Pui and Juno to resolve origins/routing; Niriti/Jim to resolve DB
  boundaries. Do not edit their application contracts without agreement.
- Done: reviewers and decisions recorded; remaining questions have owners and
  agreed response dates. Publish only Track 5 issue drafts and link dependencies;
  other tracks author their own issues. Check whether a Project already exists.

## T5-02: Test the agreed riskiest assumptions

- Supports S1; owner Kristie; depends on selection of one or two assumptions.
- Candidate A: the agreed hosted routing can preserve session, CSRF and OAuth
  callback binding. Candidate B: required plan fields/actions are supported by
  chosen provider packages. Confirm scope with the relevant application owner.
- Done: a reproducible small probe records hypothesis, success/falsification
  criterion, observed result and resulting keep/change decision. Actual provider
  behavior requires that dependency; mocks alone do not establish compatibility.
  No refresh grant or session secret appears in evidence.

## T5-03: Prepare the Postgres environment

- Supports S1/S2/R; owner Kristie; depends on DB/provider and credential decisions.
- Provision/connect the chosen environment with protected configuration and a
  bounded connection plan. Schema and migrations remain Niriti's work.
- Done: agreed runtime/migration roles and TLS connectivity are checked; a restart
  preserves test state; backup/restore access is identified. Document setup
  without checking in credentials or putting their values in Terraform state.

## T5-04: Add the separate agent deployment

- Supports S1/S2; owner Kristie; depends on Juno/Jim's runtime and identity contract.
- Done: versioned service definition has least-privilege runtime identity, bounded
  resources, protected secret references and working health checks. A deployed
  artifact is identifiable; no shared M1 grant becomes a user fallback.

## T5-05: Connect web hosting and browser routes

December 2: API and scripted Agent at `8ff8adc` are deployed behind
`https://ospsd-team5.web.app`. Hosting uses the independently built, pinned #77
UI commit `3172dd0` (still unmerged), rather than the base #70 placeholder UI.
All five anonymous routing checks passed. Runtime secret references are ready;
authenticated browser acceptance, second-user registration and the live Agent
writer/publish implementation remain pending. See
[deployment evidence](evidence/HW3_M2_HOSTING_8ff8adc.json).

- Supports S1/S2; owner Kristie; depends on T5-01 and UI/agent route/build contracts.
- Done: agreed public origin serves UI and routes API/agent interaction correctly;
  Jim's cookie/CSRF/callback behavior works in the real browser. Client assets
  and responses contain no backend/provider secret. Hosting is not auth enforcement.

## T5-06: Extend M2 delivery and release manifests

Offline preparation: [M2 delivery audit and manifest](HW3_M2_DELIVERY.md).
The draft validator is available; image build/isolated smoke are complete for
58c2a5d. The later `8ff8adc` deployment checkpoint below supersedes service
deployment status; authenticated hosted smoke remains pending.
December 1: [migration delivery preparation](HW3_MIGRATION_DELIVERY.md) adds an
allowlisted image context and strict-TLS execution guard. Follow-up removes legacy
bootstrap grants, checks the target DB and fixes Linux type checking. Kristie
repaired existing Neon defaults; disposable ACL regression and local API build
passed. December 2: API/Agent/migration images were published and isolated digest
smoke passed. Kristie applied initial migrations 001-005/040; independent Cloud
Run runtime TLS/schema/ACL verification passed. OAuth/grant-key configuration and
service/UI deployment remain pending. December 2 follow-up: M2 #70/#72/#74/#75
are integrated; #76-equivalent mandatory PostgreSQL CI and guarded 006 upgrade
preparation are added. Candidate 58c2a5d subsequently passed all CI; 006 was
applied and independently verified (32 runtime checks). Three new image digests
and isolated smoke passed; current evidence is `evidence/HW3_M2_DELIVERY_58c2a5d.json`. Jim's six provider entries have
version 1 enabled. Grant key version 1 is now initialized and independently
verified (see `HW3_GRANT_KEY_SETUP.md`); test-user confirmation and live Agent
writer/publish/hosted acceptance remain open.
See [deployment handoff](HW3_HOSTING_DEPLOYMENT_HANDOFF.md).

Current checkpoint: `8ff8adc` fixes Cloud Run startup selection without changing
legacy M1 behavior. Three images were rebuilt and isolated smoke included
`K_SERVICE`. API/Agent deployment and Hosting anonymous routing passed; #77 UI
type checks, 21 tests, lint/format and production build passed with Node 24.11.1
and pnpm 10.33.0. GitHub Actions did not execute for this commit, as confirmed by
the operator; do not describe the candidate as CI-green. No migrations were
reapplied and no secret versions changed. Full S1 and release acceptance remain
open.

- Supports S1/R; owner Kristie; depends on service builds and Niriti's migration contract.
- Done: reviewed M2 commit deploys identifiable API/agent/UI artifacts through CI,
  migration compatibility is checked, and smoke exercises the promised path.
  Failed smoke cannot mark the candidate verified. M1 remains reproducible and
  the selected recovery path restores compatible configuration/artifacts.

## T5-07: Extend monitoring and test an alert

- Supports R; owner Kristie; depends on telemetry hooks from API/agent owners.
- Done: dashboard separates API and agent outcomes, progress/completion latency,
  active work and model/provider usage; request/run IDs connect sanitized records.
  A user-visible failure reaches the named alert recipient and clears on recovery.
  Application instrumentation and budgets remain with their service owners.

## T5-08: Define capacity and build a repeatable workload

Planning prepared: [capacity and workload proposal](HW3_CAPACITY_WORKLOAD.md).
Targets remain proposed. A bounded two-user authenticated Agent progress-read
harness is implemented against merged #73, with offline transport tests. Hosted
execution, full S1/S2 wiring and measured trials remain pending deployment and
integrated application contracts. This work item is not complete yet.

- Supports S1/S2/R; owner Kristie; depends on promised scope and stable API contracts.
- Done: estimate task arrivals, calls/tokens, instance/pool concurrency and quota
  demand. Declare workload/targets and safe traffic ceilings. Harness includes
  distinct users, progress checks and approved disposable changes, plus burst,
  cancellation/retry and dependency failures. Distinguish simulated and real calls.

## T5-09: Prepare recovery tooling and runbook

- Supports R; owner Kristie; depends on migration compatibility, backup access and
  application execution-stop/reconciliation behavior from Jim/Niriti/Juno.
- Done: instructions select a known release, stop new risky work, preserve known
  effects, and restore a backup into a disposable DB. Document key recovery,
  revalidation of restored authority, possible data loss and recovery-time goals.
  Identify the next owner/contact and fallback health/communication path.

## T5-10: Measure the integrated candidate

- Supports S1/S2/R; owner Kristie; depends on T5-03 through T5-08 and functional,
  authenticated/approved scenarios supplied by the other tracks.
- Done: record commit/environment/workload/sample size, accepted and rejected
  traffic, latency, task correctness, cost and dependency failure/recovery.
  Verify no isolation/approval/duplicate-effect regression under pressure.
  Explain limitations and resulting fixes/restrictions; never label mocks as live.

## T5-11: Rehearse recovery with another operator

- Supports R; owner Kristie; depends on T5-07/T5-09 and a Track 5-external operator.
- Done: a teammate follows the runbook without author coaching, diagnoses the
  selected failure and checks alert/recovery, release restoration and disposable
  DB restore correctness. Record elapsed recovery, findings and retest failed parts.
  Coordinate with separate UI and Team5-external onboarding walkthrough owners.

## T5-12: Record the launch decision and release handoff

- Supports S1/S2/R; owner Kristie for operations; depends on T5-10/T5-11 and the
  other tracks' functional/security/model-evaluation and user-walkthrough evidence.
- Done: team records ready/restricted/not-ready for one exact revision and scope;
  remaining risks have impact, mitigation, owner and follow-up date. Name launch
  coverage, support channel and expansion/stop authority. Prepare matching release
  notes/evidence for publication; Ka Pui integrates submission links. Assign a
  separate verifier before publishing a new tag; never move existing tags.
