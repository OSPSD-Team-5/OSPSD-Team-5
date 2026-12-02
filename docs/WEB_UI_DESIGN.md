# Kickoff Web Interface — Track 1 Design Notes

**Owner:** Ka Pui Cheung (Track 1)<br>
**Milestone:** HW3 Milestone 2 (Level 2 Interface + Level 3/4 UI handoffs)<br>
**Related:** [PRODUCT_BRIEF.md](PRODUCT_BRIEF.md), [GETTING_STARTED.md](GETTING_STARTED.md), [DESIGN.md](../DESIGN.md)

## Purpose and Boundaries

The web client in `web/` gives students a visual workflow for turning a group assignment handout into an approved team plan without exposing raw API payloads, provider credentials, or unverified writes.

- **Client boundary (Level 2 & Level 3):** `web/` runs behind one public HTTPS origin alongside `/api/*` (FastAPI API) and `/agent/*` (Agent Service). It never talks to Postgres, Google Calendar, Trello, or Dropbox directly.
- **OpenAPI contract & drift check:** `scripts/export_openapi.py` exports `web/openapi.json` deterministically from `app.main:app`, and `openapi-typescript` generates `web/src/api/generated.ts`. CI fails if either file drifts from the Python app.
- **Same-origin cookie & CSRF model:** Vite proxies `/api/*`, `/agent/*`, and `/workflows/*` in local dev, and production serves `web/dist` (with SPA fallback to `index.html`) behind the same origin as `/api/*` and `/agent/*` so the host-only `SameSite=Lax; Secure; HttpOnly; Path=/` session cookie works reliably. State-changing browser requests send `X-CSRF-Token`.
- **Workspace architecture:** Persistent left navigation rail on desktop (compact top bar on mobile) framing a full-bleed **Syllabus-to-Plan Desk**: collapsible highlighted source handout on the left, 5-day sprint timeline strip and unboxed inline-editable Trello/Calendar/Dropbox rows on the right, and a docked bottom approval bar bound to the exact plan revision hash.
- **Safe rendering (Level 4.2):** All untrusted handout text, Trello titles, Calendar summaries, and model outputs render as plain React text nodes (never `dangerouslySetInnerHTML`). External links pass an explicit `https://` URL validator before rendering as clickable anchors.
- **No browser storage for sensitive data:** TanStack Query runs in memory only (no IndexedDB/localStorage cache persistence) and clears on sign-out so User A's plans cannot leak to User B on a shared browser.

## Tech Stack

- **Runtime & checks:** `pnpm`, Vite, React 19 + React Compiler, TypeScript checked with `tsgo --noEmit`, `oxlint --type-aware`, `oxfmt`, Vitest + React Testing Library.
- **Routing & async state:** TanStack Router (per-route URLs `/`, `/workflow`, `/whats-left`, `/connections`) + TanStack Query.
- **UI & styling:** `@base-ui/react` primitives (no Radix), Tailwind CSS v4, `cn` (`github.com/shadcn-ui/cn`), `sonner` toasts, `lucide-react` icons.
- **API client:** `openapi-typescript` + `openapi-fetch`.

## State Matrix

Every screen handles all states below without whole-page crashes or raw server error strings:

| Screen / Route | Default / Ready | Loading / In Progress | Empty | Partial / Validation Error | Auth / Reconnect Required |
| --- | --- | --- | --- | --- | --- |
| **Plan (`/`)** | Paste or upload `.txt`/`.md` handout + team members; editable proposal rows with destinations and revision badge. | Step progress indicator (`Reading handout → Drafting plan → Waiting for approval → Publishing`) with Cancel button. | Clear empty prompt with sample handout loader and single primary action (**Draft team plan**). | Mapped domain error copy; editing any field invalidates prior approval (`revision` hash changes) and requires re-confirming. Partial publish failure lists created items, failed step, and `leftovers`. | Inline reconnect banner for any `reconnect_required` vertical without losing the edited draft. |
| **Fixed workflow (`/workflow`)** | Hidden from primary M2 navigation because `CALENDAR_MODE=kickoff` disables the M1 shared-account route (`POST /workflows/scheduled-issues`); still reachable directly for local M1 OpenAPI client testing and uses a local preview in Demo mode. | Disabled button while request runs. | Clean blank form with sensible default next-day 30-minute window. | Maps every M1 `WorkflowError` code (`invalid_input`, `access_denied`, `provider_error`, `provider_unavailable`) + `step` + `retryable` + `leftovers` into plain next steps. | Maps `401` / `403` / `503` auth errors to clear reconnect/token guidance. |
| **What's left (`/whats-left`)** | Cutoff date picker / quick question; read-only summary grouped by deadline with validated `https://` provider links. | Non-blocking skeleton/loading row while keeping previous results visible (`placeholderData`). | Distinct empty states: *"Nothing due before [date]"* with wider-date button vs. *"Connect Trello and Google Calendar first"*. | Region-scoped error banner with Retry action; never invents items. | Prompts to connect or reconnect whichever read vertical is unavailable. |
| **Connections (`/connections`)** | Signed-in user header, Google Calendar, Trello, and Dropbox rows showing `connected` / `disconnected` / `reconnect_required`, `account_label`, and `target_label`. | Disabled button + inline spinner during disconnect or sign-out. | Signed-out card with single **Continue with Google** primary CTA. | Safe OAuth callback banner from `?provider=...&result=connected\|cancelled\|error`. | Single-click **Reconnect** action on `reconnect_required` rows; **Sign out** and **Sign out all devices**. |
