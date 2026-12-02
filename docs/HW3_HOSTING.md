# Kickoff single-origin hosting preparation

Owner: Kristie (Track 5). Status: offline preparation, not deployed or accepted.

As checked on December 1, #66 is merged; #69 auth and #70 UI are open.
Jim confirmed the Firebase conditions in chat; Kristie reports Juno verbally
confirmed bounded requests/progress. Their implementations still need hosted
verification. [Pinned-source review and blockers](HW3_HOSTING_REVIEW.md) records
the missing UI modules, path handoff and runtime/migration deployment requirements.

## Proposed provider and application requirements

Use Firebase Hosting on the existing GCP project, with one canonical HTTPS
`<project-id>.web.app` origin. This avoids a custom-domain prerequisite. This is
a working choice accepted by Jim and verbally by Juno; hosted acceptance remains
pending. A Google HTTPS load
balancer remains an alternative if the following constraints do not fit.

- Jim: Firebase forwards only the `__session` cookie to dynamic backends.
  Confirm that the host-only Secure/HttpOnly/SameSite=Lax, Path=/ session uses
  this name, and that OAuth callback binding does not depend on another cookie.
  Keep browser CSRF verification on both API and Agent writes.
- Juno: Hosting times out after 60 seconds even if Cloud Run allows longer.
  Propose an application deadline of at most 55 seconds, persisted progress and
  subsequent polling/request continuation. Confirm this fits each Agent request.
  A timeout must not automatically replay provider writes.
- API/Agent owners: rewrites retain the original path. Implement `/api/*` and
  `/agent/*` at their respective services, including callback paths and JSON
  errors. Return `Cache-Control: private, no-store` on user-specific responses.
  Static Hosting headers alone do not establish dynamic-response cache safety.
- Ka Pui: provide the actual clean-install/build commands producing `web/dist`.
  Bundled configuration must contain only public values; no backend credentials.

Sources: [cookies and caching](https://firebase.google.com/docs/hosting/manage-cache),
[Cloud Run integration and timeout](https://firebase.google.com/docs/hosting/cloud-run),
[rewrite ordering and original paths](https://firebase.google.com/docs/hosting/full-config).

## Preparation tool

From the repository root in PowerShell:

```powershell
uv run --no-sync python -m scripts.prepare_hosting
$LASTEXITCODE
```

Until the real UI is built, `result=blocked` with `Build web/dist/index.html...`
and exit code 1 is expected. The command performs no network operations. It
checks the build for reserved-route collisions, links, hidden and credential-like
files. This filename check cannot detect secrets embedded in JavaScript;
review the UI's build-time environment and generated assets separately.

After the contracts above are confirmed, the actual M2 backends are deployed
and the real UI is built, substitute the verified Cloud Run service names:

```powershell
uv run --no-sync python -m scripts.prepare_hosting --prepare `
  --api-service ACTUAL_API_SERVICE --agent-service ACTUAL_AGENT_SERVICE `
  --site ACTUAL_SITE_ID --contracts-confirmed
```

The explicit site ID prevents selecting an implicit/default Hosting site. The
confirmation flag is an operator acknowledgement, not an authentication
test. Output is the ignored root file `firebase.kickoff.local.json`; existing
files are never overwritten. Review/remove an obsolete generated file yourself
before regenerating. The config routes bare and nested API/Agent paths before
the SPA fallback. Static files take precedence in Firebase, so the tool rejects
artifacts under `api`, `agent` and `__`. `pinTag` associates Hosting releases
with Cloud Run revisions; deploying can create Cloud Run tags. It does not
roll back database migrations or external provider writes.

## Operator steps after application handoff

1. Check that the implementations match Jim/Juno's confirmations and repair the
   clean UI build noted in the review. Align the final application routes.
   No secret values are needed for this handoff. Do not register guessed callbacks.
2. In Firebase Console, select/add Firebase to the **existing** Team 5 GCP
   project. Verify its actual project ID, access and linked billing with the
   team; Cloud Run integration requires billing. Do not create a separate
   project or change billing without coordinating with the project owner.
3. Record a reviewed Firebase CLI version and its supported Node version before
   installing locally. No CLI login, installation or project change is performed
   by the preparation tool. Authenticate interactively with the project account.
4. Coordinate Cloud Run ingress/invocation settings with Jim. Firebase requests
   must reach the browser-facing services, while application session/run checks
   still reject unauthorized requests. The current Agent Terraform foundation
   stays private; this change grants no public access. Retain separate service
   identity and scoped authority for Agent-to-API calls. Do not deploy the M1 API
   as an unauthenticated substitute for the unfinished M2 service.
5. Build the UI using its owner's command, generate/review the config above,
   and record the UI hash, API/Agent revisions and exact commit. Only then use
   the reviewed Firebase CLI's `deploy --only hosting --project <actual-id>
   --config firebase.kickoff.local.json`. CI automation belongs to T5-06.
6. Check `/`, a UI deep link, `/api` and `/agent` (including nested paths).
   Missing backend paths must remain backend errors rather than SPA HTML.
   Verify query forwarding, private/no-store responses, and matching revisions.
7. With Jim/Ka Pui, test actual browser login and OAuth return, session forwarding
   to both services, denied missing/forged CSRF, run ownership, approval and logout.
   Capture sanitized outcomes; never save cookies, authorization headers or grants.

T5-05 is complete only after those hosted/browser checks. Current unit tests
validate local preparation and refusal behavior, not Firebase's runtime routing.
The [current deployment handoff](HW3_HOSTING_DEPLOYMENT_HANDOFF.md) supersedes the
earlier pinned review's open-route/build assumptions and records current blockers.

## Read-only routing probe after deployment

Use the exact deployed UI build's `index.html`, not a new local rebuild:

```powershell
uv run --no-sync python -m scripts.verify_hosting_routes `
  --origin https://ACTUAL_PROJECT.web.app --index-file web/dist/index.html `
  --execute --output docs/evidence/HW3_HOSTING_ROUTES_ACTUAL_RUN.json
$LASTEXITCODE
```

Substitute the real origin and a new output filename. The command sends only
anonymous GETs, does not follow redirects or replay cookies, and saves no bodies
or credential headers. It checks the UI/deep-link build hash, session 401, and
API/Agent errors remaining JSON/private/no-store instead of falling into SPA
HTML. A failure is a reason to inspect routing and middleware before retrying.
The December 2 candidate is deployed at `https://ospsd-team5.web.app`.
All five anonymous checks passed against the exact pinned UI index. See
[deployment evidence](evidence/HW3_M2_HOSTING_8ff8adc.json) for component commits,
digests and revisions; authenticated browser acceptance remains separate.
Passing this probe does not establish separate service identity, OAuth, sessions,
CSRF, migrations or readiness. Complete the real browser checks above separately.
