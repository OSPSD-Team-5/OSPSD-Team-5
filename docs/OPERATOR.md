# Calendar operator guide

The Calendar API and HW3 Milestone 1 workflow run on Cloud Run in project
`ospsd-team5`, region `us-central1`. `team5-calendar-demo` serves the class.
`team5-calendar-verify` is disposable. Calendar events, Trello cards, and
Dropbox summaries persist in their respective providers.

## Identify the running release

Use the traffic targets to identify the serving revision. Check each named
revision if traffic is split. Compare its `CALENDAR_RELEASE` value and image
digest with the most recent successful Deploy run for that environment.

```sh
PROJECT=ospsd-team5
REGION=us-central1
SERVICE=team5-calendar-demo
gcloud run services describe "$SERVICE" --project "$PROJECT" --region "$REGION" \
  --format='yaml(status.url,status.conditions,status.traffic)'

REVISION=replace-with-the-serving-revision
gcloud run revisions describe "$REVISION" --project "$PROJECT" --region "$REGION" \
  --format=json | jq '{revision: .metadata.name,
    image: (.status.imageDigest // .spec.containers[0].image),
    commit: (.spec.containers[0].env[] | select(.name == "CALENDAR_RELEASE") | .value)}'
```

Read Cloud Run for the serving revision. The [HW3 hosted evidence](HW3_HOSTED_DEPLOYMENT.md#hosted-evidence-2026-11-19)
and [HW2 deployed conformance record](DEPLOYED_CONFORMANCE_VERIFICATION.md)
identify the separate revisions tested for those milestones.
See the [Deploy branch rules](DEPLOYMENT.md#what-runs) before dispatching a release.

## Check health and inspect logs

```sh
URL=$(gcloud run services describe "$SERVICE" --project "$PROJECT" --region "$REGION" \
  --format='value(status.url)')
curl --fail --silent --show-error "$URL/health"
curl --fail --silent --show-error --output /dev/null --write-out '%{http_code}\n' "$URL/ready"
```

Expect 200 for process health and 204 for readiness. These probes check the
app and its startup configuration. Check provider access with an authenticated
`GET /calendars/primary`, or use the
[Calendar workflow and cleanup](DEPLOYMENT.md#5-verify-and-hand-off) when
Calendar writes need verification. For the composed endpoint, use the
[three-provider smoke and cleanup](HW3_HOSTED_DEPLOYMENT.md#5-team-3-run-then-team-1-run).

Open [Logs Explorer](https://console.cloud.google.com/logs/query?project=ospsd-team5)
or use this read-only query to inspect the last hour. Start with Cloud Run
request and platform logs if the app emits no outcome logs.

```sh
gcloud logging read \
  "resource.type=\"cloud_run_revision\" AND resource.labels.service_name=\"$SERVICE\"" \
  --project "$PROJECT" --freshness=1h --limit=40
```

For app outcomes, filter `jsonPayload.contract_operation`, `outcome`,
`failure_source`, and `release`. Use `request_id` to find the request and
`trace_id` to follow its provider calls. The
[observability guide](OBSERVABILITY.md#logs-and-correlation) defines the fields
and [SLO.md](SLO.md#runbook) explains alert thresholds and budget policy.

## Recover a release

1. Confirm the failing revision and environment. Find a successful same-environment
   Deploy run with a retained verified-release artifact, image, and usable secret
   versions. For the composed workflow, choose a run with the intended Trello
   and Dropbox integration settings. Pause automatic deploys if they could
   overwrite the recovery.
2. Dispatch **Actions → Deploy → Run workflow** from a trusted branch, select
   the affected environment, and supply the known-good **Deploy run ID** as
   `rollback_run_id`. Follow the
   [recovery procedure](DEPLOYMENT.md#6-restore-and-verify) for the repeat plan.
3. Confirm traffic, the serving commit and image, Google smoke and cleanup,
   and a no-change Terraform plan. If the composed endpoint must be available,
   repeat its separate three-provider check. If rollback fails, inspect the
   failed step and report the incident as ongoing.

Rollback restores application and configuration references. Revoke or renew
credentials and reconcile existing Calendar, Trello, and Dropbox changes
separately.

## Service-specific failure modes

| Failure | Signals | First action and recovery limit |
| --- | --- | --- |
| Google refresh grant expired or revoked, including seven-day expiry in External / Testing | Probes can pass while authenticated Calendar calls return 503 `provider_unavailable` with `retryable=false`. Inspect an `oauth.refresh` span when available. | Reauthorize the intended account and deploy a new pinned OAuth secret version. Rolling back cannot renew an expired or revoked grant. |
| Missing, malformed, or unreadable pinned OAuth or demo bearer secret | The new revision fails startup or remains unready. Check revision conditions and platform/startup logs for loading or access errors. An invalid caller bearer instead produces 401 while the service is ready. | Check pinned versions and runtime access. Restore a known-good revision if its secret versions are still usable. Restoring its configuration cannot recreate a deleted secret version. |
| Google Calendar quota, transport interruption, or provider outage | 503 `provider_unavailable` with `retryable=true` for temporary pre-write failure. Correlate `failure_source=provider` with Google client spans and the availability burn rate. | Back off and verify Google availability. Only consider a retry for a retryable outcome. A code rollback cannot remove a provider quota or outage. |
| Google may have applied a POST or PUT whose response was lost | 502 `provider_error` with `retryable=false`. Inspect the write span and outcome log. | Read back the existing event for PUT. For smoke POST, search the test calendar by run marker before retrying. Rollback cannot undo existing Calendar changes or establish whether an unknown write completed. |
| A revision passes probes but breaks Calendar behavior | The revision and traffic checks pass, then the Google smoke fails and the Deploy job skips verified-release publication. Compare app outcomes by release. | Recover using a verified same-environment run and repeat smoke/cleanup. Inspect Calendar independently for any writes from the faulty release. |
| Trello or Dropbox fails during the composed workflow | Calendar probes can pass. Inspect the workflow response's `error.code`, `step`, and `leftovers`. Use the request ID to find the corresponding outcome log. | Check pinned provider settings and follow the [workflow recovery guidance](WORKFLOW.md). Inspect every reported or uncertain leftover before repeating a write. Rollback cannot undo provider changes. |
| Cloud Run startup or telemetry stops before app outcomes reach Cloud Monitoring | Client failures or missing outcome data. Compare Cloud Run request/platform logs, probes, and recent successful smoke against missing app metrics. | Inspect revision conditions for startup failures and runtime telemetry configuration for export failures. A quiet SLO does not establish health, and recovery cannot backfill dropped telemetry. |
