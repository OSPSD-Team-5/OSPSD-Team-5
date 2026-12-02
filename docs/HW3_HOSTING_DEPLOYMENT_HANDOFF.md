# M2 hosting and runtime deployment handoff

Kristie, Track 5. December 1, 2026. Prepared with Codex assistance.
Status: foundation apply approved and performed; runtime deployment remains pending.
Current prepared candidate: `58c2a5d`. The seven migrations (001-006 and 040)
are applied; independent runtime schema/ACL/TLS verification passed. New pinned
API/Agent/migration images and isolated digest smoke are complete. Earlier
`715fea6` artifacts/evidence remain historical and were not relabeled.
No M2 API/Agent service, UI deployment or hosted acceptance has been completed.
Secret version readiness is checked separately below; values never enter this document.

## Verified current state

Read-only GCP inspection found `team5-calendar-demo` and `team5-calendar-verify`
only before foundation creation; these are M1 and must remain unchanged.
The approved foundation creates separate M2 repositories, identities and eight
empty secret containers, without a Cloud Run service. Existing state bucket:
`ospsd-team5-terraform-state`. Gcloud's default project was unset; use explicit
`--project=ospsd-team5` on operator commands.
Kristie subsequently created/reported Hosting site `ospsd-team5`, canonical
origin `https://ospsd-team5.web.app`. No application content is claimed deployed.

December 2 integration: local merge `3fd9555` incorporates M2 `d6b4c6e`,
including #70/#72/#74/#75. The published `715fea6` images and their evidence remain
historical artifacts; they are not the new integrated candidate. #77 remains an
open live-UI wiring follow-up. Merged Agent still returns no live PlanWriter and
has no Agent publish trigger; deployment alone does not supply these operations.
#76 is still open; equivalent mandatory PostgreSQL CI steps are incorporated here,
with existing Track 5 type/image/infrastructure checks retained.

| Browser path | Receiver | Rule |
| --- | --- | --- |
| `/api/auth/*`, `/api/connections/*`, `/api/runs` | API | Preserve the full path and query |
| `/agent/runs/{run_id}/turns`, `/agent/runs/{run_id}`, `/agent/runs/{run_id}/cancel` | Agent | Preserve the full path; session/CSRF forwarded to API as implemented |
| `/api/plans/*`, `/api/destinations/*`, `/api/workflows/scheduled-issues` | API, merged #72 | Per-user endpoints; do not enable the legacy M1 route |
| `/api/progress/whats-left` | API, merged #74 | Snake-case response and read limitations require UI alignment |

Agent progress now calls the authenticated API progress read directly: one
per-user quota check and no run-token insertion on each poll. Verify the actual
poll cadence, cancellation during a slow turn, logout and ownership in hosting;
the anonymous routing probe does not establish these properties.

## Separate infrastructure and access modes

- `infra/kickoff-api`: separate API repository, runtime identity and eight runtime
  secret containers. `release=null` creates foundations only. Secrets have
  Terraform destroy prevention; no values enter Terraform inputs or state.
  The API also excludes its OAuth callback platform request logs from the default
  logging sink: those URLs can contain one-time codes despite `--no-access-log`.
  Review any additional project/organization log sinks before real OAuth; this
  exclusion does not rewrite logs or automatically control other sinks.
  A separate `team5-build-verify` identity can write only the two M2 image
  repositories and Cloud Build logs; it has no Run deploy or runtime-secret role.
- `infra/agent`: existing separate Agent foundation. Now two concurrent requests,
  one maximum instance and a 55-second Cloud Run timeout. #73's request budget is
  52 seconds; Hosting's outer timeout is 60 seconds. These are bounds, not capacity
  or cancellation-latency evidence.
- API starts with one maximum instance and four concurrent requests. Track 3
  uses NullPool; this is not a four-connection pool or a proven DB connection cap.
- Both services default to private ingress with platform invocation IAM enabled.
  Explicit `browser_access_reviewed=true` permits public ingress and disables
  platform invocation IAM only after the application-review gate. API also needs
  configured Agent subject/audience. Merely setting flags is not verification.
- Firebase does not supply a platform ID token on behalf of each browser.
  Browser-facing service reachability and app authentication must both work.
  Internal API routes still verify the Agent's ID token and run/user authority.
  Do not add global invoker, Secret Manager or DB-owner rights to make a probe pass.

References: [Firebase Cloud Run integration](https://firebase.google.com/docs/hosting/cloud-run),
[Cloud Run public access](https://docs.cloud.google.com/run/docs/authenticating/public).
Platform logging: [Cloud Run logs](https://docs.cloud.google.com/run/docs/logging),
[request URL fields](https://docs.cloud.google.com/logging/docs/reference/v2/rest/v2/LogEntry).

## Operator preparation now

1. Firebase/site preparation is now reported complete: site `ospsd-team5`,
   canonical origin `https://ospsd-team5.web.app`. For reproducibility, add
   Firebase to the **existing** `ospsd-team5` project in Firebase Console.
   Select Hosting, not App Hosting. Obtain the actual site ID and HTTPS `web.app`
   origin. No Firebase client SDK, Firebase Authentication or Firestore is needed
   for this UI and Jim's backend sign-in. Site creation is deferred/on-demand in
   current Firebase; do not assume adding Firebase alone created a site.
2. Jim confirms ownership/availability of the OAuth app settings and persistent
   grant key. Existing Team5 Dropbox app reuse may be possible, but requires its
   owner's callback/scopes/test-user setup; the previous CLI login is not hosted
   OAuth verification. Google sign-in needs a Web OAuth client, not the old
   desktop Calendar client.
3. Register exact callbacks under the real Hosting origin: `/api/auth/google/callback`,
   `/api/connections/calendar/callback`, `/api/connections/dropbox/callback`, and
   `/api/connections/trello/callback`. Keep required old callbacks when reusing an app.
   Jim owns consent/test users and app secrets; share values only by the secure path.

Sources: [existing project setup](https://firebase.google.com/docs/projects/use-firebase-with-existing-cloud-project),
[default site creation](https://firebase.google.com/docs/hosting/default-site).

## Foundation provisioning

The operator explicitly approved applying the reviewed saved foundation plans.
Agent foundation completed with two additions; API/build completed with 23
additions. No existing resources were changed or deleted. A refreshed API/build
plan returned exit code 0 and "No changes" after apply.
Runtime identities: `team5-agent-verify` and `team5-api-verify`; builder identity:
`team5-build-verify` (all in `ospsd-team5.iam.gserviceaccount.com`).
Agent numeric subject: `113071899536238690531`.
The repositories are `team5-kickoff-agent-verify` and
`team5-kickoff-api-verify` in `us-central1`. The eight secret containers were initially empty; the operator has now uploaded
`DATABASE_URL` version `1`. The six provider client entries also have version 1;
the grant-key version is now 1 after independently verified initialization
(see `HW3_GRANT_KEY_SETUP.md`). For subsequent plans use
the existing operator ADC/permissions. If ADC is unavailable, the operator must authenticate
with `gcloud auth application-default login`; do not send credential files/tokens.
These commands initialize separate state prefixes and **plan**, not apply:

```powershell
$kickoffTerraform = (Resolve-Path .venv/terraform-1.13.5/terraform.exe).Path
& $kickoffTerraform '-chdir=infra/agent' init '-reconfigure' '-backend-config=bucket=ospsd-team5-terraform-state' '-backend-config=prefix=kickoff/agent/verify'
& $kickoffTerraform '-chdir=infra/agent' plan '-var=project_id=ospsd-team5' '-out=foundation.tfplan'
& $kickoffTerraform '-chdir=infra/kickoff-api' init '-reconfigure' '-backend-config=bucket=ospsd-team5-terraform-state' '-backend-config=prefix=kickoff/api/verify'
& $kickoffTerraform '-chdir=infra/kickoff-api' plan '-var-file=foundations.tfvars.example' '-out=foundation.tfplan'
```

With default variables, expect repositories, runtime/build identities, API secret
containers/IAM and the scoped callback-log exclusion, no running service.
Review the actual plan and resource names
before applying; no M1 resource should be destroyed/replaced. A state lock is
expected during planning. Do not use the existing root `infra` state for M2.

## Runtime secret references and deployment order

API secret outputs map these environment names to dedicated Secret Manager IDs:
`DATABASE_URL`, `KICKOFF_GRANT_KEY`, `KICKOFF_GOOGLE_CLIENT_ID`,
`KICKOFF_GOOGLE_CLIENT_SECRET`, `KICKOFF_DROPBOX_CLIENT_ID`,
`KICKOFF_DROPBOX_CLIENT_SECRET`, `KICKOFF_TRELLO_CLIENT_ID`,
`KICKOFF_TRELLO_CLIENT_SECRET`. Pin positive numeric versions after secure upload.
API has no migration-owner secret; Agent has no DB/provider-grant secrets.
Keep the grant key stable once ciphertext exists.

The pooled runtime DB URI must preserve `sslmode=verify-full` and
`channel_binding=require`, with an actual Linux CA path. Do not upload a URI with
a Windows CA filename. Jim's API honors the supplied URL options; the migration
guard separately stages/checks its own CA. Migration uses only the protected
direct owner connection in its one-off process.

After reviewed foundation apply, publish immutable API/Agent/migration images
through an authorized remote builder. The current Checks job builds local smoke
images only and does not publish deployable Artifact Registry digests. Select one
coordinated commit; use explicit Docker targets `api` and `agent` from #73.
The migration image is derived from the pinned API image. Build/deploy identities
and scoped registry permissions must be configured before executing a push.

`cloudbuild/kickoff-images.json` prepares the **verify** remote build, without
uploading the local working tree, ignored files or credentials. It clones the
public repo and validates/checks out the chosen full commit, builds API and Agent,
pushes API to obtain its immutable base digest, prepares the allowlisted migration
context and builds/publishes all three images. Partial build failure may leave an
API image in the registry; that is not a deployed or verified release.

After foundations are applied and the source is committed/pushed with green CI:

```powershell
gcloud services enable cloudbuild.googleapis.com --project=ospsd-team5
$kickoffBuildCommit = git rev-parse HEAD
gcloud builds submit --no-source --project=ospsd-team5 --config=cloudbuild/kickoff-images.json --substitutions="_COMMIT_SHA=$kickoffBuildCommit"
```

The operator needs Cloud Build submission and act-as permission on the dedicated
builder; no service-account key is downloaded. Record Cloud Build ID and resulting
registry digests. This configuration ran successfully as build
`fb88f2f1-432c-4dbe-bd40-b1d2b6a7b4e8` for
`715fea6b9590a265a046668e9f217410f9b790fb`. Matching GitHub Checks,
including the container-images job, passed before submission.
See `docs/evidence/HW3_M2_IMAGE_BUILD_715fea6.json` for all three immutable
image references. Image publication does not establish deployed acceptance.
Do not run the publication command before reviewing the foundations and source.
References: [custom build identity](https://docs.cloud.google.com/build/docs/securing-builds/configure-user-specified-service-accounts),
[build configuration](https://docs.cloud.google.com/build/docs/build-config-file-schema).

Apply the selected migration set only after its compatibility/recovery review.
Current merged source contains 001-006 and 040. The runner sorts by file
name; schema-count inspection is not compatibility proof. The initial test DB set was subsequently applied by Kristie and verified below;
additional Track 2 migrations still require a coordinated review. See `HW3_MIGRATION_DELIVERY.md`.
`.gitattributes` pins migration SQL to LF because the runner hashes raw bytes.
The current checkout's physical SQL line endings were normalized without SQL
content edits; Windows CRLF must not produce different recorded checksums than
Linux builds. Do not alter already-applied SQL or its recorded checksums.

Deploy API privately first with the reviewed image, origin and eight secret
versions. Capture its canonical Cloud Run URI. Configure API's Agent numeric
subject from `infra/agent`'s `runtime_subject` output and use that API URI as
both API's `KICKOFF_AGENT_AUDIENCE` and Agent's `api.audience`/base URL. Agent
uses its attached identity; no service-account key or Token Creator role is needed.
Review app auth and then explicitly enable browser access on both services.

Once the real UI build is available, prepare the explicit site configuration:

```powershell
uv run --no-sync python -m scripts.prepare_hosting --prepare `
  --api-service team5-kickoff-api-verify --agent-service team5-kickoff-agent-verify `
  --site ospsd-team5 --contracts-confirmed
```

Deploy that reviewed site configuration, then run anonymous routing and two-user
browser/OAuth/CSRF/poll/cancel/logout verification. Keep scripted mode for the
first hosted probe. #75's real-model support is not part of this acceptance.

## Application blockers before full acceptance

- #77: live UI wiring is still open; the base UI #70 has merged. Follow-up
  `3172dd0` recovers an ambiguous publish response through saved execution state.
  Recheck build/OpenAPI alignment on the final integrated source.
- #72/#74: merged. Fresh approval is session-bound; draft creation is retry-safe
  at `POST /api/internal/runs/{run_id}/turns/{turn_id}/plans`. Scenario 2 adds
  `unconfirmed` and `unavailable_providers`. These are no longer pending fixes.
- Agent: `get_plan_writer()` still returns `None`; Juno must connect the saved-plan
  writer to that finalized Track 2 path. #77's proposed
  `POST /agent/runs/{run_id}/plans/{plan_id}/publish` is not in merged Agent.
  Agree/implement that handoff with Juno/Ka Pui before full S1 acceptance.
- Gemini #75 is merged, using the existing model backend/name/API-key settings.
  Scripted remains the initial hosted mode; paid/free-tier model verification
  and key/quota setup are separate Juno-owned work.
- Migration 006 and its grants are now applied and independently verified for
  `58c2a5d`; [executed upgrade](HW3_SCHEMA_UPGRADE.md) records the source/ledger
  checks and exact runtime permissions. Do not rerun empty-schema initialization.

This handoff does not claim a deployed revision, completed product scenario or
launch readiness for the new integrated candidate.

## Secure runtime configuration handoff

Metadata inspection found no enabled versions for all eight dedicated secrets
before operator entry. This is a version inventory, not validation of OAuth apps.
Jim subsequently configured the Google/Calendar/Dropbox callbacks and Trello
origin. Metadata inspection confirmed version 1 enabled for all six provider
client entries; no value access was needed. The grant-key entry was empty at that checkpoint; Kristie subsequently initialized
version 1 and runtime cryptographic checks passed (see the setup guide).
Tester eligibility remains a separate hosted requirement: two different Google
identities, an additional Dropbox test user beyond owner-only, and actual
TA/professor assessment accounts where they connect their own providers. Do not substitute the old CLI Google client or Trello user token for
these application client IDs/secrets. Do not replace an existing ciphertext key.

The helper initializes exactly one **empty** dedicated runtime secret, never a
migration-owner connection. Default mode only lists version metadata. Upload
prompts locally with hidden input, streams the value to gcloud stdin and prints
only the secret/version reference. It does not use command-line secret values,
temporary plaintext files, Terraform or a DB connection. All version history,
including disabled/destroyed versions, blocks initialization; coordinate any
intentional update separately. It never reads existing secret contents.

For the existing verified pooled `kickoff_runtime` URL:

```powershell
uv run --no-sync python -m scripts.configure_kickoff_secret --secret DATABASE_URL --upload
$LASTEXITCODE
```

Use the `kickoff` database on the pooled Neon hostname, not owner/direct access.
Keep `sslmode=verify-full` and `channel_binding=require`; the helper replaces the
Windows `sslrootcert` with the pinned API image's certifi path:
`/service/.venv/lib/python3.14/site-packages/certifi/cacert.pem`.
If present, `connect_timeout` must be five seconds. No TLS downgrade or arbitrary
connection parameter is accepted. This does not independently verify DB identity
or the deployed connection; actual app connectivity remains an acceptance check.

Once Jim confirms the apps/key, run the same command separately with each name:
`KICKOFF_GOOGLE_CLIENT_ID`, `KICKOFF_GOOGLE_CLIENT_SECRET`,
`KICKOFF_DROPBOX_CLIENT_ID`, `KICKOFF_DROPBOX_CLIENT_SECRET`,
`KICKOFF_TRELLO_CLIENT_ID`, `KICKOFF_TRELLO_CLIENT_SECRET`, `KICKOFF_GRANT_KEY`.
Paste only the matching value at each hidden prompt. The grant key must be the
agreed Fernet key, not an arbitrary password. Record returned numeric versions
in protected deployment inputs; never send secret values in a review/chat.
If an upload fails, inspect version metadata before retrying: the server might
have committed a version despite a lost response. A successful upload is not a
successful OAuth login or provider connection.

Remaining deployment gates: reviewed migration set/recovery point and owner-only
execution; actual runtime secret versions; private API creation and its canonical
URI; Agent identity/audience binding; reviewed browser access; merged/validated UI
and final application routes; same-origin browser/OAuth/CSRF/logout/isolation tests.
Full saved-plan publication/S2 still needs Track 2/4 integration. Until these pass,
bundle 2 is not complete and bundle 3 measurements cannot be the only remaining work.


If local URL preparation fails, use the non-network diagnostic mode before any retry:

```powershell
uv run --no-sync python -m scripts.configure_kickoff_secret --secret DATABASE_URL --diagnose
$LASTEXITCODE
```

It prompts for the same URL and returns boolean checks only: role/database/host,
TLS options and supported URL shape. It never prints the URL, host, password,
query values or CA path, and performs no cloud/DB action. After a failed upload,
inspect secret version metadata first; do not assume that a lost response means
no version was created. In the initial operator attempt, subsequent metadata
inspection showed no DB secret versions. Local boolean-only diagnosis identified
`verify_full=false` with the other checks passing. The operator was instructed
to change only the URL sslmode to `verify-full` before retrying initialization;
no TLS downgrade was accepted. The corrected upload then succeeded as
`team5-kickoff-api-verify-database-url` version `1`. This registers configuration
only; Linux DB connectivity is checked separately.

Firebase CLI independently confirmed site `ospsd-team5` and its canonical
`https://ospsd-team5.web.app` URL. Project log-sink inventory contains only
`_Default` and `_Required`; no additional project sink was observed. This does
not audit inherited organization sinks. M1 services remain the only running
services at this checkpoint. The local C: drive has about 0.1 GB free, so builds
continue remotely; do not run local Docker image builds.


Published API/Agent/migration digest smoke also passed in Cloud Build
`79321c0e-a51c-47fe-bdcd-19335917dc11`: API/Agent health/readiness and anonymous
rejection, the expected Linux CA bundle path/loadability, migration imports/files,
and default migration execution refusal. Each runtime container used Docker
`--network none`, without runtime credentials. The image evidence file records
this separately from image publication and hosted acceptance.


Runtime DB preflight completed on December 2 (Eastern), execution
`team5-kickoff-db-check-715fea6-ctkcm`, using the published API digest, API runtime
identity and DB secret version 1. It used one task, no retries, a 60-second task
limit, a five-second connection timeout and read-only transaction/queries. Strict
client TLS, verify-full, required channel binding, expected database/runtime role
and restricted role flags all passed. Core application tables `kickoff_accounts`,
`kickoff_sessions` and `kickoff_agent_progress` were absent at this pre-initialization checkpoint. Initial migration was
subsequently applied and the post-migration checks are recorded below. No user rows were read and no DDL/data changes were performed.
The one-off Job definition is retained for audit and is not a public API service
or scheduled workload. Its execution/spec remain inspectable in Cloud Run.
See `docs/evidence/HW3_M2_RUNTIME_DB_715fea6.json`. The job representation follows
Google's [Cloud Run Job schema](https://docs.cloud.google.com/run/docs/reference/yaml/v1#cloud-run-job-yaml).

Current next gate: recheck test-user eligibility and finish the service/UI handoff,
then configure the services and integrate the real UI/Agent handoff. DB schema,
DB secret version 1 and the six provider client entries no longer block this
configuration step. New migrations beyond the verified seven-pair set require
a separate compatibility review. Runtime verification is recorded below. Do not mark bundle 2 complete.


### Initial schema on the empty test database

`scripts/initialize_kickoff_schema.py` is an operator-side Windows-compatible
wrapper for the existing migration runner, not a replacement SQL implementation.
The initial set is exactly 001-005 plus 040. It compares the migration SQL,
upstream runner and strict-TLS guard with the selected published commit before
prompting. SQL bytes must match exactly; Python CRLF/LF is normalized solely for
cross-platform source comparison, without changing the SQL ledger checksums.
A changed migration set or source fails before any credential prompt/DB contact.

The Direct owner URL is prompted and held only in the one-off Python process.
The existing protected ASCII CA context and `protected_url` keep verify-full and
required channel binding. A read-only owner preflight confirms the target/role,
public CREATE authority and **zero public tables**; any existing table aborts.
It then calls the upstream transaction/checksum runner once. This is initial
setup only, not a general upgrade/recovery tool, and should not be rerun after
success or an unknown outcome. The operator must keep sslmode=verify-full in the
Direct URL too. Runtime pooled credentials are rejected.

Offline source comparison passed for published commit
`715fea6b9590a265a046668e9f217410f9b790fb`. To execute the prepared initial set:

```powershell
uv run --no-sync python -m scripts.initialize_kickoff_schema --commit 715fea6b9590a265a046668e9f217410f9b790fb --execute
$LASTEXITCODE
```

This performs real schema/privilege changes, unlike the read-only Cloud Run DB
probe. This local operator process is the practical alternative to local Docker
on the space-limited Windows host; the published migration image remains
available for a separately authorized cloud owner job. Neither path gives the
owner URL to the API/Agent. Kristie reported successful application of all six migrations with matching
checksums. Separate post-migration runtime-role execution
`team5-kickoff-db-check-715fea6-t5l8c` passed;
no owner connection was persisted or uploaded.
Future Track 2 migration 006 requires a new coordinated set/compatibility review.


Post-migration runtime verification confirmed all three core tables, accounts
SELECT/INSERT, column-scoped deletion-request UPDATE, and denial of accounts
DELETE/table-wide UPDATE, public CREATE and migration-ledger SELECT. Strict TLS
and restricted runtime-role checks still passed. This is independent read-only
DB metadata/ACL verification, not a browser/API workflow or OAuth success.
DB URL version 1 and the initial six migrations are ready for the current
published source. Outstanding service startup configuration is the seven OAuth
application/grant-key secrets. No M2 API/Agent service or UI has been deployed.


## Next operation after this preparation commit

Use the [006 upgrade guide](HW3_SCHEMA_UPGRADE.md). Offline inspection may run
now; pin a full candidate commit before owner inspection/execution. The subsequent 58c2a5d operation completed read-only ledger inspection,
applied only 006 and independently verified runtime schema/ACLs. The procedure
below is historical preparation; no repeat execution is required. A rolled-back image cannot undo schema changes.
The CI prerequisite mirrors unmerged #76 rather than claiming that PR is merged.
Real PostgreSQL execution is required on the Ubuntu runner; a local Windows skip
is recorded as a skip, never an acceptance result. Existing live evidence is
retained without rewriting its candidate or implying it covers these new changes.


## Current delivery checkpoint: ready for service configuration

[Consolidated evidence](evidence/HW3_M2_DELIVERY_58c2a5d.json) records:
- Seven successful GitHub Checks jobs, including mandatory real PostgreSQL.
- Cloud Build `d1540d1a-e12f-4c30-b988-5fd650b46279`: three published digests.
- Isolated image smoke `108a3371-28fd-4d78-ac12-3cdadeee5686`: API, scripted Agent,
  seven SQL pairs and default migration refusal passed without runtime secrets.
- Operator-reported 006 success and independent runtime execution
  `team5-kickoff-db-check-58c2a5d-wnd5v`: 32 checks passed with no probe writes.

Non-secret deployment inputs are recorded in that evidence: actual image digests,
project/region/site/origin, service names, Agent numeric subject
`113071899536238690531`, DB secret version 1, provider client versions 1 and
scripted initial mode. At that pre-key checkpoint, grant-key version, canonical API URI/audience and
final web artifact were unresolved. Grant key version 1 is now registered and
verified independently; canonical API URI/audience and final web artifact remain
unresolved. Do not invent those references
or set application/browser review flags just to produce an apply plan.

Next bundle: confirm test users and final UI/Agent handoff,
configure API privately and capture its actual URI, configure Agent identity and
then review browser access/Hosting. #77 is still open, and the live PlanWriter
and Agent publish trigger are absent in this candidate. Initial auth/routing
verification and full workflow acceptance must report their different scopes.
This checkpoint has not deployed a public API/Agent service or UI. No paid Gemini
call, workload measurement, restore drill or launch approval is claimed.


## Grant-key dependency resolved

Kristie initialized API secret `KICKOFF_GRANT_KEY` version 1 after confirming no
prior secret versions and no encrypted grants/attempts in the shared DB. Actual
API runtime injection and six synthetic cryptographic checks passed. Use
`secret_versions.KICKOFF_GRANT_KEY = 1`; the key value stays out of Terraform,
Git, chat, Agent and browser. No image rebuild is needed for this configuration
reference alone. See [setup and evidence](HW3_GRANT_KEY_SETUP.md).

Basic API/Agent deployment preparation can now proceed with all eight expected
runtime secret version references. Recheck metadata and review the private plan
before apply. Complete browser/S1 acceptance still needs the live UI/Agent writer
and publish implementation, matching test accounts and hosted verification. Key
setup did not complete those tasks or deploy a service.

## December 2 deployed verification candidate

Kristie deployed API and scripted Agent from `8ff8adc`, then connected
`https://ospsd-team5.web.app`. Consolidated
[evidence](evidence/HW3_M2_HOSTING_8ff8adc.json) records actual image digests,
ready revisions, service URLs, exact audience/subject and UI hashes. All eight
API secrets remain pinned to version 1; migrations were not rerun. Agent has no
DB/provider secret access. API concurrency is 4, Agent concurrency is 2, both
have a 55-second timeout and one-instance ceiling.

The first API revision failed because Cloud Run's `K_SERVICE` selected legacy
shared-account startup validation even in Kickoff mode. `8ff8adc` isolates that
validation/readiness behavior to legacy modes; its regression and M1 checks
passed. The failed Terraform instance was untainted and updated in place with
deletion protection retained. No service, database or secret was destroyed.
Remote image smoke explicitly included `K_SERVICE` and passed. GitHub Actions
has no execution for this commit (operator confirmed), so CI success is not
claimed.

Hosting serves #77 commit `3172dd0` as a pinned verification UI, not a merged
release. A clean locked install, explicit-source lint/format, type checks,
21 UI tests and production build passed with pnpm 10.33.0 and Node 24.11.1.
Local Node 22.14 was incompatible with current UI tooling; the separate cached
runtime did not replace the system installation. Firebase forwards full `/api/*`
and `/agent/*` paths and pins the rewrites to the deployed service revisions.
All five anonymous routing checks passed against the deployed index hash.

Browser automation could not initialize (`os error 267`); actual login/callback,
provider connection, CSRF/logout and authenticated poll/cancel checks require
operator verification. Shared OSPSD is an approved Google tester; a second
personal test identity is awaiting registration. Never record cookies, grants,
CSRF tokens, callback query strings or provider secrets in evidence.

Juno's live `PlanWriter` and Agent publish route are still absent in this
candidate. Do not mark saved-plan approval/publish or full S1 as verified.
After Juno's implementation and #77 merge, integrate the exact reviewed source,
rebuild images/UI, redeploy Hosting to repin the revisions and repeat acceptance.
Then continue workload measurement and the separate operator/recovery handoff.
