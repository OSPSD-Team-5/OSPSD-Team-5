# Guarded 006 schema upgrade

Owner: Kristie Lee, Track 5. Prepared with Codex assistance.
Status: operator tooling; no database execution by preparing this document.

## What this changes

The shared database already has migrations 001-005 and 040 from candidate
`715fea6`. Merged #72 adds `006_kickoff_plans.sql` and its grants, including
`origin_turn_id` and `approved_session`. #74 needs no extra SQL. Migration order
is checked by recorded filename/checksum, not a single highest version: 006 may
be added after 040 without replaying 040. Never alter the six recorded SQL pairs.

The existing inner runner owns transactions, advisory locking and checksum
records. `scripts/upgrade_kickoff_schema.py` wraps it for this specific upgrade.
Do not use the empty-schema `initialize_kickoff_schema.py` on the existing DB.
Do not bypass the guard by calling `migrate_kickoff.py` directly.

## Gates before execution

1. Integrate/review the seven-pair source and commit the candidate. Capture its
   full SHA, applicable recovery point and owner/operator. Successful forward
   migration is not proof that reverting application images is schema compatible.
2. Inspection compares SQL, inner runner and TLS guard with that commit. SQL
   byte comparison is exact, preserving recorded LF checksums; Python CRLF/LF
   normalization is only for cross-platform source comparison.
3. Provide the intended `kickoff` DB's **Direct owner** URL at the hidden prompt,
   with `sslmode=verify-full` and `channel_binding=require`. The shared CA helper
   stages a protected ASCII path on Windows; no local PostgreSQL installation or
   Docker is required. The runtime/pooled URL cannot perform this operation.
4. A read-only preflight checks owner/DB/public CREATE authority, migration lock,
   all six initial records and matching checksums. Unknown records, changed
   checksums or a different migration set abort. Only 006 may be pending.
5. Explicit execution rechecks source, then calls the inner runner once. It
   obtains its transaction lock and rechecks recorded versions. A concurrent
   valid application may produce a no-op. There is no automatic retry.

The advisory lock used during inspection ends with its read-only transaction;
operators must coordinate the execution window. The inner migration transaction
still serializes actual SQL. This wrapper is not a general schema-upgrade engine.

## Preparation in this chat

Run this without credentials or DB contact to inspect the integrated source:

```powershell
uv run --no-sync python -m scripts.upgrade_kickoff_schema
```

Without `--commit`, the result explicitly does not claim provenance. After the
candidate is committed, pass `--commit <FULL_CANDIDATE_SHA>` for pinned offline
inspection. The SHA must contain both the merged migrations and Track 5 guard.
An upstream SHA that lacks the guarded wrapper is not the full deployment source.

## Next chat: actual operation

Replace the placeholder with the reviewed full candidate SHA. First perform
read-only owner inspection:

```powershell
uv run --no-sync python -m scripts.upgrade_kickoff_schema --commit <FULL_CANDIDATE_SHA> --check
$LASTEXITCODE
```

Expected pending set is only `006_kickoff_plans.sql`. After reviewing that output
and the recovery point, execute in a separately authorized operator step:

```powershell
uv run --no-sync python -m scripts.upgrade_kickoff_schema --commit <FULL_CANDIDATE_SHA> --execute
$LASTEXITCODE
```

Do not paste angle brackets literally. Owner URLs remain in the local process;
no owner secret is sent to API/Agent or Terraform. Output contains names and
checksums, never credential values or raw provider errors. After an uncertain
outcome inspect history before retrying; do not edit the ledger to make it pass.
If 006 already matches the ledger, execution returns a no-op without calling SQL.

Record operator output and independent runtime-role table/ACL verification. Keep
the initial six-migration evidence as historical evidence. Rebuild API/Agent and
migration images for the new integrated commit; old `715fea6` images do not contain
Track 2/Scenario 2/Gemini changes. Browser verification and launch remain separate.

For a Linux migration image, `python /service/scripts/run_kickoff_migrations.py
--execute` is the environment-injected guard. Supply the Direct owner credential
only to that one-off process; it uses the existing transaction/checksum runner.
The interactive upgrade wrapper above additionally checks the expected initial
ledger and exact candidate source for the Windows operator flow.


## Preparation validation

Pinned SQL/runner/TLS-guard comparison passed against local integration commit
`3fd9555f8e75d7d2dd740432827a39ee6bd407bf`. The six checksums in historical
operator evidence still match; the only additional filename is
`006_kickoff_plans.sql`. This was offline comparison, not a live ledger query.
Select/pin the final candidate again after committing these operator changes.

Unit tests cover changed/missing/unknown history, source drift, wrong authority,
an active migration lock, read-only inspection, successful delegation and no-op.
The disposable PostgreSQL fixture retains fresh installation and additionally
applies the initial six including 040, adds only 006, verifies no-op on repeat and
checks limited runtime grants. Local Windows without PG binaries skips that
fixture; CI locates the runner's binaries and fails if it skips. Source preparation
and simulated tests are not substitutes for the CI PostgreSQL result.
