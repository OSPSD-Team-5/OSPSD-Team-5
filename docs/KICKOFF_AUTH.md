# Kickoff accounts and provider connections

## Set up the API

Use one public HTTPS origin for the UI and its proxied API. Set
`CALENDAR_MODE=kickoff` to serve the M2 API, health and readiness routes.
The M1 shared-account workflow and interactive API docs are disabled in this mode.

| Server configuration | Purpose |
| --- | --- |
| `KICKOFF_PUBLIC_ORIGIN` | Public HTTPS origin, without a path. Register its exact callback paths below with each provider. |
| `KICKOFF_GOOGLE_CLIENT_ID`, `KICKOFF_GOOGLE_CLIENT_SECRET`, `KICKOFF_GOOGLE_REDIRECT_URI` | Google Web application credentials. The redirect URI is the public origin plus `/api/auth/google/callback`. Also register `/api/connections/calendar/callback` for Calendar consent. |
| `KICKOFF_DROPBOX_CLIENT_ID`, `KICKOFF_DROPBOX_CLIENT_SECRET` | Dropbox app key and secret. Register `/api/connections/dropbox/callback`. Enable account info read, files metadata read, and files content read/write. |
| `KICKOFF_TRELLO_CLIENT_ID`, `KICKOFF_TRELLO_CLIENT_SECRET` | Trello Power-Up key and OAuth application secret. Allow the public origin. The callback path is `/api/connections/trello/callback`. |
| `KICKOFF_GRANT_KEY` | A persistent, URL-safe Fernet key generated from 32 random bytes, supplied from the backend secret store. Use the same key on all API instances and after restart. Replacing it requires migrating existing ciphertext or asking users to reconnect. |
| `KICKOFF_AGENT_AUDIENCE`, `KICKOFF_AGENT_SUBJECT` | Expected audience of the Google-issued Agent service ID token and the specific Agent service account's numeric unique ID. |
| `DATABASE_URL` | Pooled Neon connection as `kickoff_runtime`. The API opens short connections, requires TLS for TCP, and leaves prepared-statement caching off for the pooler. |
| `DATABASE_MIGRATION_URL` | Direct owner connection in the migration environment only. |

Install dependencies with `uv sync --frozen`. Run migrations only in the separate
owner-controlled process through the guarded wrapper:

```sh
uv run python scripts/run_kickoff_migrations.py --execute
```

Inject `DATABASE_MIGRATION_URL` only into that process. The guard requires the
`kickoff` database, a Direct owner connection, `sslmode=verify-full` and
`channel_binding=require`; it replaces a copied CA path with a readable ASCII
execution-environment bundle. On Windows, use `KICKOFF_DB_CA_FILE` for the protected
ASCII bundle, or the interactive [006 upgrade procedure](HW3_SCHEMA_UPGRADE.md),
which stages the bundle and prompts for the owner URL without saving it.

The guard delegates SQL, transactions, checksum records and advisory locking to
the inner runner. Do not call `scripts/migrate_kickoff.py` directly as the operator
entry point. Existing matching migrations are skipped by name/checksum, so 006
can be added after recorded 040. The initial-empty-schema tool is not an upgrade
path. Review the source and recovery point, preserve already-applied SQL bytes,
and inspect history after an uncertain outcome before retrying.

Both roles must resolve the same schema; the runtime role needs schema usage and
only per-migration grants. The owner URL never belongs on API/Agent. Consult the
database owner before adopting manually applied tables. The API never runs
migrations at startup.

Register provider test users where required. Configure hosting, proxy and application
logs to omit callback queries and credential headers. Leave OAuth wire/debug logging
off. Secret values belong only in backend configuration.

## Browser handoff (Ka Pui)

| Action | Request and result |
| --- | --- |
| Sign in | Navigate to `GET /api/auth/google/start`. The API requests `openid`, binds the single-use 10-minute attempt to the browser and rotates its cookie on success. Callback returns to `/` or `/?signin=cancelled`. Google handles recovery for a lost sign-in method. |
| Load session | `GET /api/auth/session` returns `user.id`, `csrf_token` and `connections`. A 401 prompts sign-in. The host-only `__session` cookie is Secure, HttpOnly and SameSite=Lax, with a 24-hour absolute lifetime. |
| Connect or reconnect | Navigate to `GET /api/connections/{provider}/start` for `calendar`, `dropbox` or `trello`. Calendar and Dropbox use PKCE and offline access. Trello uses OAuth 1.0a, a 30-day consent request, and a provider-reported expiration. |
| Return from consent | Reload session status after the fixed `/connections?provider=…&result=connected`, `cancelled` or `error` redirect. A mismatched, expired or replayed attempt is rejected. Starting consent again supersedes the user's previous pending attempt for that provider. |
| Display connection | Show `status` and `account_label`. A connection can be `disconnected`, `connected` or `reconnect_required`. The selected execution destination comes from the plan; `target_label` remains null until there is a resolved destination. |
| Disconnect | `DELETE /api/connections/{provider}`. The API removes local grant material and returns `provider_revocation`. For `unconfirmed`, direct the user to the provider's connected-app settings to remove Kickoff. Disconnect before switching external accounts. |
| Sign out | `POST /api/auth/logout` revokes this session; `POST /api/auth/logout-all` revokes all sessions for this user, including a lost device. Both return 204. The local account and valid provider connections survive. |

Send the session cookie and its `X-CSRF-Token` on browser writes. User-specific API
responses carry `Cache-Control: private, no-store`. A 429 includes `Retry-After`.
The fixed-window limits are 12 sign-in starts per observed client address and 120
authenticated requests per user per minute. Behind Hosting, verify the API's trusted
proxy/client address configuration before tuning the sign-in limit. The application
does not parse arbitrary forwarded addresses.

## Agent and tool handoff (Juno and Niriti)

1. The browser posts to `/api/runs` with its cookie and CSRF header. It receives
   only `run_id`. Keep this authorization binding separate from saved plans or
   conversations, which must survive logout.
2. On a browser request, the Agent forwards the original `__session` cookie to
   `POST /api/internal/runs/{run_id}/authorize/{operation}`. It supplies its own
   Google service ID token in `Authorization: Bearer …`. Forward the browser's
   CSRF header for `chat`, `cancel` and `publish`. `progress` is read-only.
   The API checks service identity, initiating session and owner. Success returns
   an opaque backend-only `run_token` valid for at most five minutes. Renew via
   the same route with the same checks. Keep it out of prompts and browser replies.
3. For a tool call send the service ID token and `X-Kickoff-Run-Token`.
   A FastAPI handler declares its required operation, e.g.
   `owner: Annotated[str, Depends(run_owner(Operation.PUBLISH))]` on a route with
   a UUID `run_id` path parameter. Import these from `app.kickoff_run_access`.
   Use this verified owner in every object query. Check again before each provider
   operation in a multi-step publish. An in-flight request may still finish.
4. Track 2 calls `get_connection(store, owner, Provider.CALENDAR)` (or `DROPBOX`,
   `TRELLO`) from `app.kickoff_grants` with the API-verified owner. The result
   contains the external `account_id`, current `access` token, `scopes` and
   epoch-seconds `expires`. Construct the selected package with these credentials
   explicitly. For Calendar pass in-memory Google Credentials with the granted
   scopes; Dropbox accepts an SDK client constructed with the access token;
   Trello also needs the app key and the approved list ID.
5. A missing or revoked grant raises `ReconnectRequired`. Translate it into
   the agreed workflow 409, step and leftovers. A transient failure raises
   `ProviderUnavailable` and preserves the grant. For confirmed provider rejection
   call `report_revoked(store, owner, provider, access)` with the exact access
   object used. Stale reports cannot invalidate a replacement credential.
   Track 2 owns checking all required connections and resolved destinations,
   revision approval and atomic execution. A scoped run token alone never approves
   a plan. After logout start a new run for a saved draft and obtain fresh approval.

## Account removal

Ask the student to sign out and sign in again with Google. Within five minutes
of sign-in the UI can send `POST /api/auth/deletion-request` with the cookie,
CSRF header and JSON `{"confirm":"delete my account"}`. HTTP 202 records a request,
blocks new sign-ins for that account, revokes all its sessions and removes its
active provider grants. Display any providers in `revocation_unconfirmed` and
direct the student to their connected-app settings. Existing files, events and
cards in external accounts remain under the user's control.

The operator identifies pending requests by `kickoff_accounts.deletion_requested_at`
and local account ID. Track 2 and the Agent owner must stop/reconcile in-flight work
and purge the owner's saved drafts, plans, conversations, approvals and run history.
After that reconciliation the migration owner can remove the account row in a
user-scoped transaction and verify that its dependent Track 3 rows are gone.
The API runtime has no permission to delete account rows. Coordinate with Track 5
on backup retention and restoring deletion records before confirming final erasure.

## Verification

`uv run pytest -q tests/test_kickoff_*.py` covers controlled browser flows, separate
users and sessions, credentials, quotas and service identity. To run the additional
database test, point `KICKOFF_TEST_PG_BIN` at a local PostgreSQL 16 bin directory
and run `uv run pytest -q tests/test_kickoff_postgres.py` as a non-root user.
It starts a private socket-only cluster, migrates it, restarts it and removes it
after the test. All provider calls in these tests are simulated.

For hosted acceptance use two test accounts and the actual HTTPS origin. Check
the Google and three provider callbacks, verify which account each label identifies,
restart both services and reopen the client. Confirm the original session and valid
connections still work. Verify sign-out ends access through both API and Agent.
Record the revision, status codes, provider-side revocation results and outstanding
work. Arrange the outside-team walkthrough after UI, Agent and workflow integration.
