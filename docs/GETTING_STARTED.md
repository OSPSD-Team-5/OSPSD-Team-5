# Kickoff — Getting Started

Kickoff turns a group assignment handout into an editable team plan, then publishes approved tasks to Trello, milestones to Google Calendar, and a shared Markdown plan to Dropbox.

## 1. Run Locally (Development)

### Prerequisites

- Python 3.14 with `uv`
- Node.js 22+ with `pnpm`

### Start the API service

From the repository root:

```sh
uv sync --frozen
uv run uvicorn app.main:app --reload --port 8000
```

Configure your local test credentials (`.env.trello`, `token.json`, `DROPBOX_*`, `STORAGE_ROOT_PATH`, `PYTHON_DOTENV_DISABLED=1`) as documented in [README.md](../README.md) and [DESIGN.md](../DESIGN.md) when running against live providers.

### Start the Web App

```sh
cd web
pnpm install --frozen-lockfile
pnpm dev
```

Open `http://localhost:5173`. In development, Vite proxies `/api/*`, `/agent/*`, and `/workflows/*` to local backend services so the browser, API, and Agent stay on one origin (same-site cookies and CSRF work without cross-origin workarounds).

## 2. Quick Schedule (Level 2 Fixed Workflow)

1. Open **Quick schedule** (`/workflow`) in the left sidebar.
2. Enter a task title, date, start time, and end time.
3. Click **Schedule across apps**.
4. Kickoff calls `POST /workflows/scheduled-issues` through the generated OpenAPI client and shows confirmed Trello, Calendar, and Dropbox record IDs (plus one-click copy) or, on failure, the failed step and any `leftovers` to verify before retrying.

## 3. Turn a Handout into a Team Plan (Scenario 1)

1. Open **Connected apps** (`/connections`) in the sidebar, sign in with Google, and connect Google Calendar, Trello, and Dropbox.
2. Open **Plan desk** (`/`), paste or upload a `.txt`/`.md` handout, and add your teammates.
3. Click **Draft team plan** to open the Syllabus-to-Plan Desk with your highlighted source handout beside the 5-day sprint strip and editable plan rows.
4. Click any title, owner, due date, milestone time, or Dropbox path to edit inline. Any edit clears prior approval so only the exact revision you reviewed is published.
5. Check the approval box in the docked bottom bar and click **Publish plan**, then copy the published links or open created items directly.

## 4. Check What's Left (Scenario 2)

1. Open **Upcoming** (`/whats-left`).
2. Pick a quick cutoff pill (or choose any date) and click **Check**.
3. Kickoff reads open Trello cards and upcoming Calendar milestones and groups them by day with direct links back to each service.

## 5. Regenerate the OpenAPI Client and Run Checks

Whenever the Python API routes or schemas change, regenerate the typed frontend client and verify no drift:

```sh
uv run python scripts/export_openapi.py
pnpm --dir web run generate:api
pnpm --dir web run check
```
