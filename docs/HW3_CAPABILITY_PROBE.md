# Track 5 assumption test: Kickoff provider capabilities

Owner: Kristie Lee (Member 4 / Track 5). Prepared with Codex assistance.

## Hypothesis, observations and decision

Hypothesis: the current packages can express Kickoff's essential publish/read
operations without adding provider-specific fields to shared contracts. If not,
adjust product scope or explicitly extend a package; do not silently bypass it.
Ka Pui requested Scenario 2 reads as well as the publish fields in the team thread.

Offline observations from the installed dependencies after integrating M2
`782b1d3` (Calendar implementation 0.2.0, issue contract 1.1.0):

- `IssueCreate` accepts `title` only. `Issue` exposes `id` and `title` only.
  Native assignee/due-date inputs are rejected. A prefixed title of 256 characters
  passes; 257 fails. The prefix consumes the title budget; no silent truncation.
- Calendar exports `UpcomingCalendarService.list_upcoming`; this is an
  implementation extension, not a method promised by every shared Calendar provider.
- `list_issues(limit=10)` is a bounded snapshot with no cursor in the current
  contract. Do not present it as an exhaustive project backlog or infer due dates,
  assignees or completion state from missing fields or a missing listed item.

Decision: retain authoritative owner/due/completion state in Kickoff, include
owner/due in the Dropbox plan and use a validated title prefix for display.
Track 1/2 implement this product representation. The probe does not implement
plan storage, date filtering or determine what counts as completed work.
Real provider read/upload checks below remain pending operator execution.

## Scope and safety

`scripts/verify_kickoff_capabilities.py` defaults to offline inspection. With
`--execute` it reads at most ten issues, reads upcoming timed Calendar events in
the next seven days, and creates **two small synthetic Markdown files** under
`STORAGE_ROOT_PATH`: a handout and a UTF-8 plan. It verifies exact downloaded bytes
and deletes only its confirmed documents, checking absence afterward.

No Trello card or Calendar event is created/updated/deleted. Empty lists are valid
call evidence but not populated-result verification. This is not PDF parsing,
a three-write publish scenario, an independently observed run, per-user isolation,
agent/UI, deployed API, or authenticated browser-session verification.

Unknown upload outcomes retain their paths for manual inspection. A failed
cleanup or interrupted write must be inspected before retrying. Never bulk-delete
the test folder or unrelated files. Responses, provider errors, credentials,
document contents and private issue/event titles are omitted from evidence.

The current M2 root still pins Team 4 implementation **1.0.0**. Track 2 owns
adopting 1.1.0 and explicitly selecting each user's grant/list. This tool uses
the existing test-account dependency and reports the installed pin; its results
must not be described as verification of 1.1.0 or M2 per-user wiring. Recheck the
affected calls after that implementation is integrated.

## Run offline first

After the M2 merge, run frozen sync and reinstall the non-editable Calendar package:

```powershell
uv sync --frozen --reinstall-package team5-calendar
uv run --no-sync python -m scripts.verify_kickoff_capabilities
```

Default inspection constructs no providers and requests no credentials. The
report includes base commit, dirty status, package versions/pins and source hashes.
An uncommitted merge is recorded as dirty; commit merge and probe before real
execution so the provider evidence identifies a reviewable source revision.

## Operator live execution

Use the same PowerShell session holding the intended Team 5 test-account settings:

- `TRELLO_API_KEY`, `TRELLO_TOKEN`, `TRELLO_LIST_ID` and optional selector
  `ISSUE_TRACKER_IMPLEMENTATION=team4_trello`.
- `CALENDAR_TOKEN_FILE`: absolute path to the already authorized test-account
  token. With no setting the tool resolves repository `token.json`. It never
  launches browser consent. Authorize separately if necessary.
- Existing [Dropbox configuration](HW3_STORAGE_AUTH.md): `PYTHON_DOTENV_DISABLED=1`,
  `STORAGE_ROOT_PATH`, app key/secret and refresh token or absolute token-file path.
  Use the dedicated test folder and selected `STORAGE_IMPLEMENTATION`.

Do not paste credentials into chat. Confirm the three intended test accounts
before allowing the two Dropbox writes. Database setup is unrelated to this probe.

```powershell
$capabilityFile = 'docs/evidence/HW3_CAPABILITY_' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.json'
uv run --no-sync python -m scripts.verify_kickoff_capabilities --execute --output $capabilityFile
Write-Output "ExitCode=$LASTEXITCODE"
Write-Output "EvidenceFile=$capabilityFile"
```

The output file must be new; existing evidence is never overwritten. Expect
`result=passed`, both reads passed, both document checks passed, both cleanup
entries `confirmed absent`, and no uncertain paths. If failed, stop and inspect
the sanitized stage and any known paths before another run. Do not repeat an
uncertain upload automatically. Share summary/exit code/evidence filename first;
review the evidence before adding only the final relevant record to Git.

Browser assumption testing remains separate: Jim's session/run/CSRF endpoints,
the real UI/Agent and hosted routing must exist before that experiment can run.
