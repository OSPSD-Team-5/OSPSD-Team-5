# Track 5: Agent Cloud Run foundation

Owner: Kristie Lee (Member 4 / Track 5). Prepared with Codex assistance.

Status: the operator-approved foundation apply created the separate Agent
repository and runtime service account (two additions, no changes or deletions).
No Agent Cloud Run service or image was deployed. Merged #73 now supplies the
entrypoint and authentication handoff; hosted acceptance remains pending.

## Contract and ownership

Juno and Jim confirmed the following working handoff in the November 28 team
thread, reflected in the updated [Track 3 proposal, PR #66](https://github.com/OSPSD-Team-5/OSPSD-Team-5/pull/66):

- One HTTPS browser origin. The API checks session/CSRF and creates a run;
  the browser receives only its ID. Chat/progress/cancel then reach the Agent.
- The Agent asks the API to validate the browser session, run owner and CSRF for
  writes. Jim owns these checks and issues a scoped run token over the backend
  connection. Agent tool calls carry service identity plus run authority.
- Separate Agent Cloud Run service, port 8080, `/ready`, `/health`, bounded
  request-based execution and progress polling. Waiting for approval ends the
  request; a new authorized request publishes the exact approved revision.
- Agent state is persisted through the API. No Agent DB secret, user provider
  grants or downloaded service-account key are required.
- Proposed image entrypoint: `uvicorn agent.main:app --host 0.0.0.0 --port
  "${PORT:-8080}"`. Juno owns the actual application and build/dependency contract;
  this infrastructure does not force an unimplemented command into the image.

The root Calendar infrastructure and deployment guards remain unchanged. The
new root at `infra/agent` uses separate state, runtime identity and image repository.
The one-line CI matrix addition runs fmt/validate/mock tests for this root. It
does not enable M2 deployment or add cloud credentials to checks.

## Configuration

| Input / environment | Meaning |
| --- | --- |
| `project_id`, `environment` | Existing GCP project; default environment `verify`, region `us-central1` |
| `release` | Null by default: repository and runtime account only; no Cloud Run service. Deployment requires full commit SHA and sha256 digest of an existing reviewed image |
| `application_ready` | Default false. Explicit operator gate after real app/health/identity smoke review; setting a boolean alone is not verification evidence |
| `api.service_name` | M2 API service in the same project/region; scopes `roles/run.invoker` to this service only |
| `api.service_url`, `api.audience` | Canonical Cloud Run API URL; this initial setup requires the same value for audience. Do not substitute the browser origin or target the shared-account M1 API |
| `KICKOFF_API_BASE_URL`, `KICKOFF_API_AUDIENCE` | Injected from `api`; non-secret |
| `KICKOFF_MODEL_BACKEND` | Default `scripted`; probe needs no key |
| `KICKOFF_MODEL_NAME` | Required input for a non-scripted backend; Track 4 chooses actual supported backend/model names |
| `KICKOFF_MODEL_API_KEY` | Optional existing Secret Manager secret ID + positive numeric version. No secret value is supplied to Terraform; scripted mode forbids a key |
| `KICKOFF_RELEASE` | Full reviewed application commit for provenance |
| `PORT` | Cloud Run supplies 8080 from the configured container port; do not set this reserved env variable manually |

Terraform creates no model secret version and reads no secret value. The attached
runtime service account has no project-wide roles: only optional access to one
model secret and invoker on the specified API. The existing deployer identity
does not automatically have access to this new root; CI delivery/IAM is step 6.

To select Gemini for a reviewed Agent rollout, add
`-var-file=gemini.tfvars.example` after the existing Agent deployment inputs
in the `terraform -chdir=infra/agent plan` command. The opt-in file references
`kickoff-gemini-api-key` version 1. Check that the version is enabled in Secret
Manager before applying the plan. For a different secret reference, copy the
file to a local `.tfvars` file and edit the name and version there. Use the
Agent's existing deployment state and review the plan before applying it.

## Access and execution limits

Updated probe limits: zero minimum instances, one maximum instance, two concurrent
requests, 55-second timeout, 1 CPU and 512 MiB. CPU is request-bound. Juno must stop
work within a smaller application deadline, persist progress and not rely on work
continuing after the request. These are conservative probe limits, not load-test
results or product capacity promises.

The service defaults to internal/load-balancer ingress and **IAM invocation checks
enabled**, with no public invoker grant. This deliberately is not a working public
browser route yet. A session cookie alone does not satisfy Cloud Run IAM. Step 5
must review the single-origin ingress/public-access arrangement with Jim/Juno,
verify application session/CSRF enforcement, then change platform access as needed.
`browser_access_reviewed=true` now supports the reviewed Firebase arrangement,
requiring `application_ready=true`. It changes ingress and platform invocation
checks explicitly, not app authentication. Do not set it merely to make a probe
pass. [Current deployment handoff](HW3_HOSTING_DEPLOYMENT_HANDOFF.md) records the
separate API root, exact paths, identity bootstrap and remaining app prerequisites.

An Agent's invoker grant proves only service access. The API must still verify
identity/token audience and run/session/approval authority in application code.
For a private API, Cloud Run ID-token authentication and the app's opaque run
token need distinct agreed headers. Jim/Juno own that exact wire contract. No
`roles/iam.serviceAccountTokenCreator` or service-account key is needed just to
use the Agent's attached runtime identity through the Cloud Run metadata service.

## Offline verification and later operator actions

Use Terraform **1.13.5**, matching CI. The machine's globally installed 1.17.1
does not satisfy the repository's existing `~> 1.13.0` constraint. A verified
1.13.5 binary is available locally under `.venv/terraform-1.13.5/terraform.exe`;
this is ignored and has not replaced the global installation.

```powershell
& .\.venv\terraform-1.13.5\terraform.exe -chdir=infra/agent fmt -check -recursive
& .\.venv\terraform-1.13.5\terraform.exe -chdir=infra/agent init -backend=false -input=false -lockfile=readonly
& .\.venv\terraform-1.13.5\terraform.exe -chdir=infra/agent validate -no-color
& .\.venv\terraform-1.13.5\terraform.exe -chdir=infra/agent test -no-color
```

Mock tests do not contact GCP or remote state. The provider version matches the
existing repository's Google 7.46.2; this root records its own official
Windows/Linux lock hashes instead of assuming the copied lock covers both.

Before an actual plan/apply, obtain the GCP project, admin permissions, state
bucket and the new state prefix **`kickoff/agent/<environment>`**. Never reuse
`calendar/<environment>` or its initialized state directory. Review/apply only
this new root with the named operator; do not apply the old Calendar release
manifest to it. Foundation provisioning is optional until code/IAM is ready.

Deployment then requires Juno's real buildable image and health endpoints, Jim's
session/run/service identity contract, the actual M2 API service URL/audience,
reviewed platform routing and a permitted deployer. Publish the image by digest,
smoke authorized and unauthorized calls, and record the deployed revision and
evidence. Neither a mocked test nor a planned entrypoint satisfies these gates.

Sources: [Cloud Run service authentication](https://docs.cloud.google.com/run/docs/authenticating/service-to-service)
and [Terraform Cloud Run v2 service](https://registry.terraform.io/providers/hashicorp/google/latest/docs/resources/cloud_run_v2_service).
