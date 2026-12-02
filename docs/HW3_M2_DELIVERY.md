# M2 delivery preparation

Owner: Kristie, Track 5. This is offline preparation, not a deployment pipeline.

## Existing deployment audit

The current `.github/workflows/deploy.yml` deploys one Calendar service using
the root Terraform stack. Its push list and deploy-job guard exclude
`hw3/milestone-2`. The rollback helper's `TRUSTED_BRANCHES` also excludes M2.
The workflow runs checks, gates deployment with environment configuration,
uses workload identity, serializes releases and records a verified artifact only
after revision checks and real Calendar smoke/cleanup. These controls remain
unchanged. Its smoke does not establish M2 browser sessions, Agent authority,
approval, per-user connections, UI correctness or migration compatibility.

Do not add M2 to that branch list or reuse M1 global provider grants as an M2
fallback. M2 needs a coordinated API/Agent/UI release with its own reviewed
permissions, smoke and recovery contract. The existing workflow can still run
checks on manual invocation; the deploy-job guard must remain in effect.

## Proposed manifest v1

`infra/kickoff-release.example.json` is an intentionally incomplete draft.
Copy it to an operator-selected working file and fill references as they become
available. Do not put credentials, database URLs, user grants or decrypted
environment configuration in it. Unknown fields are rejected.

- `commit`: full source commit used to build the coordinated candidate.
- `api` / `agent`: Artifact Registry image references pinned by SHA256 digest,
  hash of the canonical non-secret service configuration, and explicit
  environment-name to Secret Manager numeric-version mappings.
- `web`: SHA256 of the actual distributable archive and of the exact routing
  config used for deployment. The index-only hash from hosting preparation is
  insufficient to identify the entire UI build.
- `migration`: schema revision, compatibility-review status and a reference to
  the reviewed recovery notes. Niriti/Jim determine the applicable schema,
  migration command and compatibility contract. The manifest does not execute it.
- `model`: scripted/provider backend, provider model name when applicable and
  SHA256 of the versioned prompt/config bundle. The model key belongs in the
  Agent's secret-reference map, never in this object.

Canonical configuration hashing should use UTF-8 JSON with sorted keys and
compact separators (`json.dumps(value, sort_keys=True, separators=(",", ":"))`).
Hash configuration containing secret **references**, never plaintext secrets.
Build/archive creation and environment-variable inventories are future delivery
work; this validator does not generate artifacts or prove their existence.

From the repository root:

```powershell
uv run --no-sync python -m scripts.check_kickoff_release infra/kickoff-release.example.json
$LASTEXITCODE
```

Expected: exit 0, a list of unresolved references, `verified=false`. This only
means the draft has an accepted structure. Require resolved references with:

```powershell
uv run --no-sync python -m scripts.check_kickoff_release PATH_TO_CANDIDATE.json --require-resolved
```

The example must fail that second check. Setting `status=candidate` also
requires all references and migration review. Even a resolved candidate is not
a verified release: hashes, image provenance, actual secret inventories, schema
compatibility and hosted outcomes still require independent checks. A manifest
claim of `verified=true` is deliberately not accepted. M1 verified artifacts
retain their existing separate format and cannot be fed into this validator.

## Work remaining before delivery can be enabled

December 1 preparation: [separate migration context and strict execution guard](HW3_MIGRATION_DELIVERY.md)
are available. They do not create a cloud job or change the existing API image.
Jim's #71 review is addressed in the working tree: bootstrap no longer grants
blanket public access/defaults, the migration guard requires the `kickoff` DB,
and Windows-only ctypes code is explicitly platform-gated for Linux mypy.
Kristie reported successful removal of the existing Neon defaults before any
public application tables existed. A disposable PostgreSQL bootstrap/migration
regression checks the account DELETE boundary and retained required access.
The merged Track 3 API built locally; remaining image/smoke checks encountered
a Docker read-only storage error. These local results do not enable cloud release
or resolve #72/#73's saved-plan, retry, approval and publishing handoffs.

1. Ka Pui supplies the real UI build command and public configuration inventory.
   Juno supplies the Agent build/entrypoint and real runtime settings. Jim/Niriti
   supply the M2 API build, authentication and schema/migration commands.
2. Confirm the hosting cookie/deadline requirements in `HW3_HOSTING.md`, the
   actual project/services and canonical origin. Review browser-facing access
   separately from Agent-to-API identity; keep the Agent foundation private now.
3. Implement artifact building, provenance capture, scoped deployment identity
   and environment approval. Limit deployment credentials to the intended M2
   resources; do not give release CI administrator access to all infrastructure.
4. Review migration order, forward/backward compatibility and recovery before
   routing traffic. A code/Hosting rollback cannot undo schema or provider writes.
5. Add revision/readiness, authenticated browser/session, approval/execution,
   controlled failure, readback and cleanup smoke. Do not mark a candidate
   verified after offline checks or unauthenticated health alone. Preserve
   sanitized evidence and distinguish failed verification from failed deploy.
6. Link the actual release's artifacts, config/secret versions and evidence;
   select a compatible known-good recovery target. Independent operator recovery
   and the final readiness decision remain T5-09 through T5-12 work.

No cloud changes, migration, deployment or credential transfer is needed to run
the preparation checks. Existing unit tests exercise M1 release safeguards and
the new manifest's rejection paths; they are not hosted M2 verification.
