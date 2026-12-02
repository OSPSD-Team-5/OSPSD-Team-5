# Track 5 hosting integration review

Kristie (Track 5), December 1, 2026. Prepared with Codex assistance.
Read-only review; nothing posted to GitHub, merged, migrated or deployed.

## Reviewed sources and current decision

- [PR #69](https://github.com/OSPSD-Team-5/OSPSD-Team-5/pull/69),
  `6fd7126685f331776972449c6a0f9ad2038b495b`.
- [PR #70](https://github.com/OSPSD-Team-5/OSPSD-Team-5/pull/70),
  `df9a06fc91c8be4afd179e63c4545902c994a76d`.
- Both were open when checked. #66 is merged. These PR snapshots were downloaded
  into ignored `.venv/hosting-review-20261201` directories, leaving this branch
  unchanged. No provider credentials or database connection were used.

Jim confirmed the Firebase cookie/callback/cache conditions in team chat.
Kristie reports Juno verbally confirmed the bounded request/progress conditions.
Do not ask for those same confirmations again; implementation/hosted verification
remains separate. The UI build is currently blocked, so T5-05 is still incomplete.

## #69: compatible parts and deployment handoff

Source inspection confirms `__session`, Secure/HttpOnly/SameSite=Lax/Path=/,
session-bound OAuth attempts, fixed `/connections` return and API
`Cache-Control: private, no-store`. API/browser paths retain `/api/*` without
proxy stripping. Internal run-authority endpoints check Agent identity as well
as user/session/run authority; Hosting itself supplies neither authorization.
The response-model changes and moving disconnect revocation after its DB
transaction are present in the reviewed head. Track 3 tests were not executed
in this review environment; their PR/CI results are separate evidence.

Before deployment:

- Use `CALENDAR_MODE=kickoff`; never expose the shared-account M1 service as the
  M2 substitute. A `/ready` 204 in this source does not establish DB/OAuth health.
- Set the actual canonical `KICKOFF_PUBLIC_ORIGIN`. Google Web sign-in callback:
  `/api/auth/google/callback`; Calendar consent: `/api/connections/calendar/callback`;
  Dropbox: `/api/connections/dropbox/callback`; Trello:
  `/api/connections/trello/callback`. Register the exact origin and paths only
  after choosing the real Hosting project/site.
- Supply the configuration names documented in `docs/KICKOFF_AUTH.md`: Google,
  Dropbox and Trello app configuration, persistent `KICKOFF_GRANT_KEY`, pooled
  runtime `DATABASE_URL`, and API-side `KICKOFF_AGENT_AUDIENCE` /
  `KICKOFF_AGENT_SUBJECT`. The latter subject is the Agent service account's
  numeric unique ID, not its email. Coordinate the audience with the Agent's
  actual ID-token request; do not guess from the variable name.
- Run `scripts/migrate_kickoff.py` only in an authorized migration environment
  with direct-owner `DATABASE_MIGRATION_URL`. The existing Dockerfile and
  `.dockerignore` omit scripts/migrations; this command cannot run from that
  image as-is. T5-06 must provide a reviewed migration execution path.
- Preserve the tested `verify-full`, CA and channel-binding connection settings
  in runtime/migration configuration. #69 accepts weaker `require` by default;
  do not silently use the default. The CA path must exist in the actual host or
  container, not refer to a Windows-only local file.
- Review database concurrency separately: #69 uses `NullPool`, not a four-slot
  app pool. The earlier capacity proposal is not an implemented connection cap.

## #70: reproducible UI blocker and unresolved routes

The pinned source has no `web/src/lib` directory, while client/screens/tests
import `@/lib/errors`, `@/lib/utils` and `@/lib/plan-revision`. A fresh source
archive, rather than the author's working tree, exposes the omission. Root
`.gitignore` contains `lib/`, which can hide these files from Git.

Reproduction: Node 22.14.0, pinned pnpm 10.33.0; frozen-lockfile dependency
installation succeeded with lifecycle scripts disabled. Running the installed
`tsgo --noEmit` (the `typecheck` package script) failed with TS2307 for the three
missing modules, plus downstream implicit-any errors. The installed `vite build`
(the build package script) also failed with three `UNLOADABLE_DEPENDENCY` errors
for those same modules after transformation. This is not a passing
clean-build result. Ka Pui should include the intended library files and narrow
the ignore rule, then rerun checks from a clean checkout. Do not fabricate
replacement utility implementations in Track 5 to make this build pass.

Documented build commands, after the source is repaired:

```powershell
pnpm --dir web install --frozen-lockfile
pnpm --dir web run check
```

The build script uses Vite with no custom output directory, matching the agreed
`web/dist`. These commands are future operator instructions, not a claim that
the current PR passed them here.

Two integration decisions remain for Ka Pui/Niriti/Juno:

1. UI draft/publish/progress currently call `/api/plans/draft`,
   `/api/plans/publish` and `/api/progress/whats-left`. Align them with the agreed
   API-started run and `/agent/*` chat/progress/cancel contract. Track 5 should
   route the agreed paths, not invent application proxy or approval behavior.
2. Quick schedule calls legacy `/workflows/scheduled-issues`, outside the current
   Hosting API rule and rejected by #69's kickoff-mode middleware. Either supply
   a per-user authorized M2 endpoint and update the UI or explicitly defer this
   screen. Do not add a rewrite to the M1 global-credential endpoint as a fix.

## Next acceptance boundary

Repair/review #70, finish #69 review and integrate agreed upstream changes before
testing the combined release. Obtain the actual Agent implementation and Track 2
endpoint contracts. Only then deploy the reviewed services/UI and run the anonymous
probe documented in `HW3_HOSTING.md`, followed by the two-user browser/OAuth/CSRF
and logout checks. The anonymous probe cannot prove revision identity, database
readiness, provider consent or correct Agent authorization on its own.
