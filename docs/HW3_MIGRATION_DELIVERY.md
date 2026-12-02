# One-off M2 migration delivery preparation

Owner: Kristie, Track 5. Prepared with Codex assistance, December 1, 2026.
December 2 update: images for historical candidate `715fea6` were published and
isolated digest smoke passed. Kristie applied the initial six migrations and
independent Cloud Run runtime TLS/schema/ACL checks passed. Latest M2 now adds
006; [guarded upgrade](HW3_SCHEMA_UPGRADE.md) and mandatory disposable PostgreSQL
CI were prepared; 006 is now applied for `58c2a5d` and all 32 independent
runtime metadata checks passed. Three new image digests and isolated smoke are
recorded in `docs/evidence/HW3_M2_DELIVERY_58c2a5d.json`. No M2 hosted
acceptance is claimed. The December 1 baseline below is retained as history;
local Docker repair is not required when runner-based image checks are used.
Current status: [deployment handoff](HW3_HOSTING_DEPLOYMENT_HANDOFF.md).

## Boundary and inputs

PR #69 at `6fd7126685f331776972449c6a0f9ad2038b495b` supplies the migration
runner and five schema/grant pairs. The existing API Dockerfile excludes them.
Keep the M1 Dockerfile, deployment allowlist and rollback format unchanged.
The new tool prepares a separate, minimal build context based on a reviewed API
image digest; it does not modify the API image or execute database commands.

The source inspection validates paired, non-empty files and unique version
names, then calculates the same `sha256(ddl + NUL + grants)` checksums as #69's
runner. It does not prove SQL correctness, migration compatibility or provenance.
Record the selected integrated commit separately in the M2 release manifest.

Current verification: #69's five pairs passed inspection and bootstrap/migration
ACL regression on a disposable local PostgreSQL server. API image build succeeded
locally; further container checks are pending recovery of a Docker read-only
storage error. No published image digest or hosted success is claimed.

Review follow-up checks: 1,137 offline tests passed and 2 opt-in tests skipped
(`tests`, excluding the separately run shared-conformance file). The disposable
Docker ACL regression passed separately. Ruff and Windows/Linux-targeted mypy
passed. Linux-targeted mypy here means `mypy --platform linux` on the host; the
actual Linux-container mypy attempt was blocked by Docker storage failure.
The two controlled shared Calendar conformance classes passed separately
(58 tests); they did not call live providers.
The local API image built, but container smoke did not pass; the initial helper
needed an import-path correction and the subsequent storage failure prevented
acceptance. Agent image build and migration-image smoke also remain incomplete.
Kristie reported only 0.3 GB free on C: when the storage errors occurred.
Recover local disk space and restart Docker before retrying image verification;
do not infer an application defect or a verified release from this result.

### CI alternative for the limited local disk

The `container-images` job in Checks builds disposable API/migration images on
GitHub's Ubuntu runner after normal checks pass. It runs anonymous API smoke,
checks migration dependencies/files, and verifies the migration image refuses
execution without `--execute`. Runtime containers use `--network none` and no
database/provider secrets; no image push, cloud deployment or migration occurs.
It saves a scoped `kickoff-image-checks` artifact only after these checks pass.

The smoke context shares the production Dockerfile renderer and source allowlist,
using a fixed local CI base tag. Production preparation still requires a pinned
Artifact Registry digest. CI image success is not a deployable release manifest.
If Agent source is present in the same checkout, the job builds the explicit
API/Agent targets and checks scripted Agent readiness and anonymous rejection.
Otherwise the result explicitly says Agent verification is pending; an API-only
checkout cannot establish #73's image or the integrated application is ready.

This job is newly prepared and needs a push/CI run before claiming it passed.
It avoids further local image growth; local Docker repair is not an application
release prerequisite if equivalent image checks run successfully on the runner.

## Preparation commands

After the migration source is integrated into the selected release checkout:

```powershell
uv run --no-sync python -m scripts.prepare_kickoff_migrations
$LASTEXITCODE
```

The current working tree has the merged Track 3 runner and SQL after Kristie's
upstream merge. An explicit `--source-root` can also inspect a pinned PR snapshot
without merging it; such a review snapshot is not a coordinated production release.

Once an actual M2 API image has been built from the selected release:

```powershell
uv run --no-sync python -m scripts.prepare_kickoff_migrations `
  --api-image ACTUAL_ARTIFACT_REGISTRY_IMAGE_AT_SHA256_DIGEST `
  --output .venv/kickoff-migration-context
$LASTEXITCODE
```

Replace the placeholder with the full immutable image reference; mutable tags
are rejected. Existing output directories are never overwritten. The generated
context contains only the SQL pairs, upstream runner, Track 5 guard, Dockerfile
and checksum metadata. It excludes checkout credentials, tokens, `.env`, app
source and user grants. No Docker command runs during preparation.

The generated image inherits the API image's frozen dependencies, which must
include #69's psycopg binary support and certifi. It copies the migration files,
retains a non-root user and replaces the entrypoint with the guard. It has no
default execution argument: starting it without `--execute` must exit 1 before
reading a connection secret or contacting Postgres. Do not assume preparation
success means that the image builds or its dependencies work.

## Runtime settings and strict connection guard

| API service only | Migration process only |
| --- | --- |
| `CALENDAR_MODE=kickoff` | Direct-owner `DATABASE_MIGRATION_URL` |
| Pooled `DATABASE_URL` using `kickoff_runtime` | Optional `KICKOFF_DB_CA_FILE` available inside the process |
| Persistent `KICKOFF_GRANT_KEY` | No provider grants, OAuth tokens or grant encryption key |
| Canonical `KICKOFF_PUBLIC_ORIGIN`, Google/Dropbox/Trello app configuration | Explicit execution approval and `--execute` |
| `KICKOFF_AGENT_AUDIENCE` and Agent service account numeric `KICKOFF_AGENT_SUBJECT` | Separate least-privilege migration identity/secret access |

Use the exact app-configuration names in #69's `docs/KICKOFF_AUTH.md`; the Track 5
release manifest stores numeric Secret Manager references, not their values.
Do not put the owner URL on the API service or the migration image build args.

The migration guard requires the database path to decode to exactly `/kickoff`.
It accepts a PostgreSQL URI, rejects `kickoff_runtime`, known
Neon `-pooler.` hosts, duplicate/unsupported query options and explicitly weak
TLS settings. It adds `sslmode=verify-full` and `channel_binding=require` when
omitted. It loads a CA at a readable ASCII path and replaces any URL-embedded CA
path with the actual process path: use `KICKOFF_DB_CA_FILE` for an approved custom
CA, otherwise the API image's certifi bundle. A Windows-only CA filename cannot
be copied blindly into a Linux deployment. The upstream runner still checks the
actual database role; hostname/username checks alone do not establish authorization.

Supported URI query options are `sslmode`, `channel_binding`, `sslrootcert` and
`connect_timeout`. If the intended deployment needs a different schema or query
option, review that contract instead of weakening or bypassing the guard.
The script never prints connection values. The API's own TLS configuration must
also preserve strict verification; this migration wrapper does not configure it.

## Steps remaining before real execution

1. Integrate the reviewed auth/migration source. Jim/Niriti confirm the migration
   set, schema/search path, runtime privileges and compatibility with Track 2's
   tables. Recovery must account for existing data and ciphertext-key retention.
2. Build the actual API image and migration image from that coordinated source;
   capture immutable digests and migration checksums. Check dependency imports
   and the default blocked entrypoint without injecting any DB credential.
3. Configure a separately authorized one-off execution environment and protected
   direct owner secret. Confirm the actual target database and backup/recovery
   point. Do not run migrations at API startup or automatically retry uncertain
   outcomes. The current existing deployment workflow is not wired to this step.
4. Only after review, explicitly execute the migration image with `--execute`.
   Verify recorded checksums, expected schema/grants and the runtime-role app
   connection. A migration transaction or advisory lock does not establish that
   a code rollback is compatible with the new schema.
5. Connect migration success to the M2 deployment gate and authenticated smoke.
   Readiness alone cannot mark the release verified. Record the selected commit,
   both image digests and sanitized execution/verification results.

No user credential entry or Docker installation/startup is necessary for this
preparation commit. The real cloud job, its IAM and integrated deployment gates
remain T5-06 work after the application/migration contract is complete.
