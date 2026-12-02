# M2 hosting and runtime deployment handoff

Kristie, Track 5. December 1, 2026. Prepared with Codex assistance.
Status: foundation apply approved and performed; runtime deployment remains pending.
No secret values, images, application migrations or hosted acceptance were executed.

## Verified current state

Read-only GCP inspection found `team5-calendar-demo` and `team5-calendar-verify`
only before foundation creation; these are M1 and must remain unchanged.
The approved foundation creates separate M2 repositories, identities and eight
empty secret containers, without a Cloud Run service. Existing state bucket:
`ospsd-team5-terraform-state`. Gcloud's default project was unset; use explicit
`--project=ospsd-team5` on operator commands.
Kristie subsequently created/reported Hosting site `ospsd-team5`, canonical
origin `https://ospsd-team5.web.app`. No application content is claimed deployed.

The working tree incorporates merged #73 (`88c3b91`, M2 merge `9fdc77e`).
#70/#72/#74/#75 remain separate unmerged work. #73 provides scripted draft,
progress and cancel, not the complete saved-plan/publish flow.

| Browser path | Receiver | Rule |
| --- | --- | --- |
| `/api/auth/*`, `/api/connections/*`, `/api/runs` | API | Preserve the full path and query |
| `/agent/runs/{run_id}/turns`, `/agent/runs/{run_id}`, `/agent/runs/{run_id}/cancel` | Agent | Preserve the full path; session/CSRF forwarded to API as implemented |
| `/api/plans/*`, `/api/destinations/*`, `/api/workflows/scheduled-issues` | API, after #72 | Per-user endpoints; do not enable the legacy M1 route |
| `/api/progress/whats-left` | API, after #74 | Snake-case response and read limitations require UI alignment |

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
`team5-kickoff-api-verify` in `us-central1`. All eight secret containers are empty. For subsequent plans use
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
registry digests. This configuration is prepared/tested offline but **not yet run**.
Do not run the publication command before reviewing the foundations and source.
References: [custom build identity](https://docs.cloud.google.com/build/docs/securing-builds/configure-user-specified-service-accounts),
[build configuration](https://docs.cloud.google.com/build/docs/build-config-file-schema).

Apply the selected migration set only after its compatibility/recovery review.
Current merged source has 001-005 and 040; #72 adds 006. The runner sorts by file
name; schema-count inspection is not compatibility proof. No production app
migrations were performed here. See `HW3_MIGRATION_DELIVERY.md`.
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

- #70: logout UI fix and wiring to final routes/responses; rebuild/re-export the
  client after backend integration. Preview/demo data is not provider evidence.
- #72: session-bound fresh approval, idempotent draft creation, and precise Trello
  revocation handling remain review issues. Wait for fixes before real publishing.
- #73: `get_plan_writer()` still returns `None`; the real saved-plan writer and
  publish handoff need Track 2/4 implementation. Deployment alone cannot add them.
- #74: approved-list tracking, bounded-list completeness and optional due dates
  still need the reviewed fixes before trusting Scenario 2 results.

This handoff does not claim a live URL, deployed revision, completed product
scenario or launch readiness.
