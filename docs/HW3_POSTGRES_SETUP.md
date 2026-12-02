# Track 5: managed Postgres setup on Windows

Owner: Kristie Lee (Member 4 / Track 5). Prepared with Codex assistance.

## Decision and current status

Use Neon managed Postgres for the initial Kickoff environment. This is Track 5's
environment choice, not a completed deployment or an application-driver decision.
Supabase is a viable alternative, but its free direct endpoint uses IPv6 and
IPv4 requires a session pooler; its free plan also requires manual backups.
Neon's separate direct/pooled connections fit our operational tooling. Check
current limits in the project console; this document does not promise free-tier
capacity or a paid recovery window.

No local PostgreSQL server, pgAdmin, WSL or Docker is required for setup. The
operator script uses a separately locked Psycopg binary distribution and CA
bundle. It does not change the app's driver, root dependencies or root lockfile.
The tool only prompts for credentials; it neither prints nor saves them.

Prepared: transactional limited-role bootstrap, TLS/privilege checks and an opt-in
committed-write/reconnect/cleanup probe. Pending: operator account/project creation,
real connectivity/role/persistence checks, protected credential handoff and later
application integration. No live DB evidence or backup restoration is claimed.

## 1. Create the dedicated environment in the browser

1. Sign in at <https://console.neon.tech> with the account intended to manage the
   team's environment. Use a team-owned organization where available; do not share
   sign-in passwords. Arrange a second authorized operator before launch.
2. Create project `team5-kickoff` on the free plan. No paid upgrade is needed for
   this setup. Select an available US region near our Cloud Run `us-central1`
   deployment; AWS US East (Ohio), if offered, is a reasonable initial choice.
   Record the actual provider/region; cross-cloud latency must be measured later.
3. Choose supported stable Postgres 17 if available. Record the actual major
   version for a matching/newer `pg_dump` client in the later recovery drill.
4. Select the default branch from the sidebar's project/branch menu. Under
   **Postgres database > Databases**, choose **Add database**, name it **`kickoff`**
   and select the existing project owner role. Use that same owner for bootstrap
   and initial migrations. Leave any default `neondb` alone. The script refuses
   other database names.
5. In **Connect**, choose that branch, database `kickoff`, and its owner role.
   Turn **connection pooling off** and copy the **PostgreSQL connection URL**,
   not a `psql '...'` shell command or a SQLAlchemy URL. Store it privately as
   the migration/admin direct URL. Do not post it or put it in a tracked file.
6. Generate and save a unique runtime password in a password manager: at least
   32 characters, using only letters, digits, `_` and `-` for straightforward
   URL substitution. Do not create the runtime role in the Neon Console: Console
   roles receive `neon_superuser` membership. The script creates it through SQL.

## 2. Bootstrap once from the repository's PowerShell

```powershell
uv run --script --locked scripts/postgres_environment.py bootstrap
$LASTEXITCODE
```

Paste the **owner direct URL** at the hidden URL prompt. Enter the new runtime
password twice at the next prompts. Nothing appears as you type/paste; press Enter.
Do not put credentials in command arguments, screenshots, chat or shell history.
The first execution downloads its isolated Python dependencies, not a database.

Expected output: `result=passed`, `operation=bootstrap`, `runtime_role=created`,
and exit code 0. The transaction creates `kickoff_runtime` with no elevated role
flags, grants application DML on `public` objects and sequences, and creates only
`track5_ops.persistence_probe` for operational checks. It removes `public` CREATE
from PUBLIC in this dedicated DB. It does not create accounts, sessions, plans or
other application tables. Existing runtime roles cause a stop, not a password reset.

The owner remains the initial protected migration/backup identity, not an app
identity. Default grants cover tables created by that migration owner in `public`;
if Niriti uses another owner/schema, update grants in that migration handoff.
Runtime lacks DDL/elevated privileges, but this alone does not enforce user
isolation: the API/auth owners still enforce access to each user's records.

## 3. Prepare the runtime URLs privately

Start with the owner direct URL. Replace its username with `kickoff_runtime` and
its password with the runtime password. Keep the endpoint, database and query
parameters. The password's URL-safe alphabet avoids percent-encoding ambiguity.
Do not include the owner password anywhere in the runtime URL.

```text
postgresql://kickoff_runtime:<runtime-password>@<direct-endpoint>/kickoff?sslmode=require
```

Save this privately as **runtime direct URL**. Obtain the pooled endpoint from
Neon's Connect dialog with pooling enabled; replace its owner credentials in the
same way to obtain **runtime pooled URL**. Do not guess its hostname. Verify that
only the pooled endpoint contains `-pooler.`. Use the direct owner URL for bootstrap,
migrations and future backup/restore; use the pooled runtime URL for initial app
integration after its driver is checked for transaction-pool compatibility.

The operator tool forces certificate/hostname verification and channel binding,
even if the copied URL says `sslmode=require`. Its TLS check uses the client's
libpq `connection.pgconn.ssl_in_use`, not the server's `pg_stat_ssl.ssl`, which
describes a different hop behind a proxy. A false backend-hop flag does not
prove the client connection is unencrypted; the tool still rejects a client
connection without TLS and retains strict verification/channel binding.
On Windows, a non-ASCII certifi path
is copied to a unique ASCII directory under `PROGRAMDATA` (normally
`C:\ProgramData`). A protected Windows ACL allows only the owner and SYSTEM,
is inherited by the CA file, and is set when the directory is created. The copy
is kept through the synchronous handshake and removed afterward, including when
the connection fails. Failure to create the protected ASCII directory stops the
operation; it never downgrades TLS or uses an unprotected shared CA file.

To check this locally **without a connection URL, DB connection or bootstrap**:

```powershell
uv run --script --locked scripts/postgres_environment.py ca-check
$LASTEXITCODE
```

Expect `result=passed`, `ca_file_exists=true`, `ca_path_ascii=true`,
`ca_bundle_loadable=true` and `database_contacted=false`. This loads the CA with
Python's SSL library; it is not a live libpq/Neon handshake verification.
If a prior bootstrap failed due to the certificate path, confirm this result
before separately deciding whether to retry bootstrap.

Other application drivers must
configure equivalent protection themselves; their TLS behavior is not verified
by this tool.

## 4. Verify real connections and persistence

```powershell
uv run --script --locked scripts/postgres_environment.py check --persistence
$LASTEXITCODE
```

Paste **runtime direct URL** at the hidden prompt. Expected JSON fields:
`result: passed`, `tls: verified`, `runtime_privileges: limited`,
`persistence: passed after reconnect`, `cleanup: confirmed absent`; exit code 0.
The tool inserts one UUID marker, commits, reads it through a second connection,
deletes only that marker and confirms absence through a third connection.
This proves DB reconnect persistence, not application restart/resume correctness.

Run the same command again, supplying **runtime pooled URL**, and expect the same
checks. If any write/commit/cleanup is uncertain, preserve the printed probe marker
and stop before retrying. Errors deliberately omit driver details to protect URL
passwords; report the command stage and sanitized output, not the credential.
Never rerun bootstrap blindly or drop/recreate the project to fix a failed probe.

For a sanitized, read-only diagnosis use `diagnose` instead of retrying writes:

```powershell
uv run --script --locked scripts/postgres_environment.py diagnose --inspect-marker <32-hex-marker>
$LASTEXITCODE
```

Supply the runtime URL at the hidden prompt. Repeat `--inspect-marker` for other
known markers. The command opens a read-only transaction, reports failed identity/
privilege checks as booleans, and reports each requested marker as present/absent.
Connection/query errors expose only a fixed stage and an allowlisted SQLSTATE,
never raw provider messages or URLs. It does not create/delete rows, reset grants
or run bootstrap. A failed check is evidence to investigate, not permission to
grant the app owner privileges. Preserve both output and markers for reconciliation.

## Runtime grants and the historical bootstrap repair

Bootstrap now grants only database CONNECT, public schema USAGE and the explicitly
scoped `track5_ops.persistence_probe` access. Application tables use the grants in
each reviewed migration. Do not grant blanket access to existing/future public
tables: it would bypass the account-deletion boundary in Track 3.

Existing environments can be inspected without mutation:

```powershell
uv run --script --locked scripts/postgres_environment.py audit-access
$LASTEXITCODE
```

Supply the kickoff **owner direct URL** at the hidden prompt. Output inventories
runtime table privileges and relevant default grants, not account data or secrets.
`result=passed` means the inventory completed; it is not privilege acceptance.

For the historical bootstrap defaults **before any public application objects
exist**, the narrow repair is:

```powershell
uv run --script --locked scripts/postgres_environment.py revoke-bootstrap-defaults --apply
$LASTEXITCODE
uv run --script --locked scripts/postgres_environment.py audit-access
$LASTEXITCODE
```

This serializes with the migration runner and revokes only the current owner's
historical table/sequence defaults. It refuses existing public objects or default
grants from another owner/global scope. Do not use it to repair an already
migrated schema: review actual object/column grants against migrations instead.
Never rerun bootstrap on an existing runtime role or apply grants broadly to
make a permission error disappear.

On December 1 Kristie reported successful owner-side repair and reinspection:
`default_grants=[]`, `public_tables=[]`. Thus no application migrations had been
verified there in that inspection. The disposable PostgreSQL regression separately
runs fresh bootstrap, reproduces/removes old defaults, applies the actual migration
files and checks forbidden account DELETE, allowed column UPDATE, probe access,
and no implicit grants on a future table. It is not Neon/TLS acceptance.

Opt in locally after installing the locked dependencies and starting Docker:

```powershell
$env:KICKOFF_TEST_DOCKER_POSTGRES = '1'
uv run --no-sync pytest tests/test_bootstrap_migrations_docker.py -q
Remove-Item Env:KICKOFF_TEST_DOCKER_POSTGRES
```

The test uses only a UUID-named disposable PostgreSQL container, a loopback-only
port and generated fixture credentials, then removes that container and its test
volume. It never uses `DATABASE_URL` or a Neon secret. Normal offline CI skips it.
Docker port behavior: [official documentation](https://docs.docker.com/engine/network/port-publishing/).

## Handoff and later completion gates

- Send teammates only project/branch/database, region, server major version,
  role purposes and verification results in ordinary chat. Share URLs through
  the team's secure channel/password manager, restricted to those who need them.
- Proposed configuration: `DATABASE_URL` = pooled runtime URL;
  `DATABASE_MIGRATION_URL` = direct owner URL. These are deployment interface
  proposals until Niriti/Jim confirm their app's names and driver requirements.
  Keep these distinct; browser/agent/model responses never receive either URL.
- Cloud Run/CI integration will reference Secret Manager versions, not embed URLs
  in Terraform values/state or workflow files. That wiring belongs to later CI/CD
  work; no `gcloud` write or secret publication happens in this step.
- Initial pool budget proposal: one API instance, at most four app DB connections
  per instance and two operator/migration connections. This is not a measured
  launch limit. Include Agent/other instances before increasing scaling.
- Keep production-like test data disposable. Before backup drills, create a
  separate disposable target; restore into it rather than overwrite the app DB.
  Later Linux CI or a container can supply version-compatible `pg_dump`/
  `pg_restore` without installing a PostgreSQL server on Windows. A Neon branch
  clone is useful but does not by itself demonstrate backup-file restoration.
- Record actual results with revision/environment when run. Do not call Track 5
  DB integration complete until role/connectivity/persistence checks and credential
  handoff pass. Application migrations, two-user isolation, app restart/session
  renewal and backup/restore remain separately owned implementation/verification.

## Sources checked for this decision

- [Neon roles](https://neon.com/docs/manage/roles): Console/API role privileges
  versus limited SQL-created roles.
- [Neon pooling](https://neon.com/docs/connect/connection-pooling): transaction
  pooling; use direct connections for migrations and native backup tools.
- [Neon secure connections](https://neon.com/docs/connect/connect-securely).
- [Neon pg_dump backups](https://neon.com/docs/manage/backup-pg-dump).
- [Psycopg binary installation](https://www.psycopg.org/psycopg3/docs/basic/install.html):
  bundled client libraries, no local PostgreSQL server required.
- [Supabase connections](https://supabase.com/docs/guides/database/connecting-to-postgres)
  and [free-plan backups](https://supabase.com/kb/faqs/platform/free-plan-backups).
