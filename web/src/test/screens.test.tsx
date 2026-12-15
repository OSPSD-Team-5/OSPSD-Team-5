import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { setCsrfToken } from "@/api/client";
import { SAMPLE_HANDOUT } from "@/api/preview-data";
import { AppProvider, SESSION_QUERY_KEY } from "@/components/app-context";
import { addCalendarDays, getBrowserTimeZone, todayCalendarDay } from "@/lib/utils";
import { router as appRouter } from "@/router";

function renderApp(initialPath: string, { previewMode = false } = {}) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const testRouter = createRouter({
    routeTree: appRouter.routeTree,
    history: createMemoryHistory({ initialEntries: [initialPath] }),
  });

  const view = render(
    <QueryClientProvider client={queryClient}>
      <AppProvider initialPreviewMode={previewMode}>
        <RouterProvider router={testRouter} />
      </AppProvider>
    </QueryClientProvider>,
  );
  return { ...view, queryClient };
}

afterEach(() => {
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
  setCsrfToken(null);
  window.history.replaceState({}, "", "/");
});

describe("Quick schedule screen (Level 2 fixed workflow)", () => {
  it("posts through the generated OpenAPI client when live and keeps 401 sessions out of Offline state", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = input instanceof Request ? input.url : String(input);
      if (url.includes("/api/auth/session")) {
        return Promise.resolve(
          new Response(JSON.stringify({ detail: "Sign in required." }), {
            status: 401,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      return Promise.resolve(
        new Response(
          JSON.stringify({
            issue: { id: "6749a0000000000000000001", title: "Kickoff team check-in" },
            event: {
              id: "evt_123",
              title: "Kickoff team check-in",
              start: "2026-12-01T15:00:00Z",
              end: "2026-12-01T15:30:00Z",
            },
            summary: {
              id: "scheduled-issue-6749a-evt_123.md",
              markdown: "# Kickoff team check-in\nSaved summary.",
            },
          }),
          { status: 201, headers: { "Content-Type": "application/json" } },
        ),
      );
    });

    const user = userEvent.setup();
    renderApp("/workflow", { previewMode: false });

    await waitFor(() => {
      expect(screen.getByText(/sign in with google/i)).toBeInTheDocument();
    });
    expect(screen.queryByText("Offline")).not.toBeInTheDocument();

    setCsrfToken("csrf-test-123");
    await user.click(await screen.findByRole("button", { name: /schedule across apps/i }));

    expect(
      await screen.findByText("Scheduled in Trello, Calendar, and Dropbox"),
    ).toBeInTheDocument();
    expect(screen.getByText("6749a0000000000000000001")).toBeInTheDocument();
    expect(screen.getByText("evt_123")).toBeInTheDocument();
    expect(screen.getByText("scheduled-issue-6749a-evt_123.md")).toBeInTheDocument();

    const workflowCall = fetchMock.mock.calls.find(([arg]) => {
      const url = arg instanceof Request ? arg.url : String(arg);
      return url.includes("/workflows/scheduled-issues");
    });
    const requestArg = workflowCall?.[0];
    if (!(requestArg instanceof Request)) {
      throw new Error("Expected fetch to be called with a Request instance");
    }
    expect(requestArg.headers.get("X-CSRF-Token")).toBe("csrf-test-123");
  });

  it("uses a local preview result in Demo mode without sending a network request", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");
    const user = userEvent.setup();
    renderApp("/workflow", { previewMode: true });

    await user.click(await screen.findByRole("button", { name: /schedule across apps/i }));

    expect(
      await screen.findByText("Scheduled in Trello, Calendar, and Dropbox"),
    ).toBeInTheDocument();
    expect(screen.getByText("evt_preview_01")).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("shows failed step and leftovers on a 502 partial failure without leaking raw text", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = input instanceof Request ? input.url : String(input);
      if (url.includes("/api/auth/session")) {
        return Promise.resolve(
          new Response(JSON.stringify({ detail: "Sign in required." }), {
            status: 401,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      return Promise.resolve(
        new Response(
          JSON.stringify({
            error: {
              code: "provider_error",
              message: "RAW_SECRET_INTERNAL_STACK_TRACE",
              retryable: false,
              step: "summary",
              leftovers: [
                { kind: "issue", id: "T4-999", state: "created" },
                { kind: "summary", id: null, state: "uncertain", path: "/ospsd/plan.md" },
              ],
            },
          }),
          { status: 502, headers: { "Content-Type": "application/json" } },
        ),
      );
    });

    const user = userEvent.setup();
    renderApp("/workflow", { previewMode: false });

    await user.click(await screen.findByRole("button", { name: /schedule across apps/i }));

    expect(
      await screen.findByText(/external service failed \(dropbox summary\)/i),
    ).toBeInTheDocument();
    expect(screen.getByText("T4-999")).toBeInTheDocument();
    expect(screen.getByText("/ospsd/plan.md")).toBeInTheDocument();
    expect(screen.queryByText(/RAW_SECRET_INTERNAL_STACK_TRACE/)).not.toBeInTheDocument();
  });
});

describe("New plan studio (Scenario 1)", () => {
  it("invalidates approval when a drafted task is edited and publishes after re-approval", async () => {
    const user = userEvent.setup();
    renderApp("/", { previewMode: true });

    await user.click(await screen.findByRole("button", { name: /try an example/i }));
    await user.click(screen.getByRole("button", { name: /draft team plan/i }));

    const checkbox = await screen.findByRole("checkbox", { name: /approve 3 trello tasks/i });
    const publishButton = screen.getByRole("button", { name: /publish plan/i });
    expect(publishButton).toBeDisabled();

    await user.click(checkbox);
    expect(publishButton).toBeEnabled();

    const firstTaskTitle = screen.getByLabelText("Task 1 title");
    await user.type(firstTaskTitle, " updated");

    expect(screen.getByText(/plan edited/i)).toBeInTheDocument();
    expect(publishButton).toBeDisabled();

    await user.click(checkbox);
    await user.click(publishButton);

    expect(await screen.findByText("Your team plan is live")).toBeInTheDocument();
  });

  it("runs the live Agent turn, clarification, Track 2 revision/approval, and publish flow", async () => {
    const planId = "11111111-1111-4111-8111-111111111111";
    const runId = "22222222-2222-4222-8222-222222222222";
    const listId = "507f1f77bcf86cd799439011";
    let turnCount = 0;

    vi.stubEnv("TZ", "America/New_York");
    const revisions: unknown[] = [];
    const approvalPayloads: unknown[] = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = input instanceof Request ? input.url : String(input);
      const method = (
        input instanceof Request ? input.method : (init?.method ?? "GET")
      ).toUpperCase();

      if (url.includes("/api/auth/session")) {
        return new Response(
          JSON.stringify({
            user: { id: "acct-live-1" },
            csrf_token: "csrf-live-1",
            connections: [
              {
                provider: "calendar",
                status: "connected",
                account_label: "a@nyu.edu",
                target_label: "Primary",
              },
              {
                provider: "trello",
                status: "connected",
                account_label: "@team5",
                target_label: null,
              },
              {
                provider: "dropbox",
                status: "connected",
                account_label: "a@nyu.edu",
                target_label: null,
              },
            ],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }

      if (url.endsWith("/api/plans") && method === "GET") {
        return new Response(JSON.stringify({ plans: [] }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }

      if (url.includes("/api/destinations/trello/lists")) {
        return new Response(JSON.stringify({ lists: [{ id: listId, label: "Kickoff / To Do" }] }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }

      if (url.endsWith("/api/runs") && method === "POST") {
        return new Response(JSON.stringify({ run_id: runId }), {
          status: 201,
          headers: { "Content-Type": "application/json" },
        });
      }

      if (url.includes(`/agent/runs/${runId}/turns`) && method === "POST") {
        turnCount += 1;
        if (turnCount === 1) {
          return new Response(
            JSON.stringify({
              run_id: runId,
              turn_id: "33333333-3333-4333-8333-333333333331",
              status: "awaiting_input",
              message: "What day is the final demo?",
              draft: null,
              plan_id: null,
              revision: null,
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        return new Response(
          JSON.stringify({
            run_id: runId,
            turn_id: "33333333-3333-4333-8333-333333333332",
            status: "awaiting_approval",
            message: null,
            draft: null,
            plan_id: planId,
            revision: 1,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }

      if (url.endsWith(`/api/plans/${planId}`) && method === "GET") {
        return new Response(
          JSON.stringify({
            plan_id: planId,
            revision: 1,
            digest: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            author: "agent",
            approved: false,
            plan: {
              assignment_title: "HW3 Final Sprint",
              tasks: [{ id: "t1", title: "Ship web UI", owner: "Ka Pui", due_date: null }],
              events: [
                {
                  id: "e1",
                  title: "Demo day",
                  start: "2026-12-02T15:00:00Z",
                  end: "2026-12-02T16:00:00Z",
                },
              ],
              trello_list_id: null,
              summary_folder: null,
            },
            destinations: [
              { provider: "trello", id: null, label: null, account_id: "trello-acc" },
              {
                provider: "calendar",
                id: "primary",
                label: "Primary calendar",
                account_id: "cal-acc",
              },
              { provider: "dropbox", id: null, label: null, account_id: "dbx-acc" },
            ],
            execution: null,
            updated_at: 1_764_700_000,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }

      if (url.endsWith(`/api/plans/${planId}/revisions`) && method === "POST") {
        revisions.push(
          input instanceof Request
            ? await input.clone().json()
            : await new Response(init?.body).json(),
        );
        return new Response(
          JSON.stringify({
            plan_id: planId,
            revision: 2,
            digest: "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
            author: "user",
            approved: false,
            plan: {
              assignment_title: "HW3 Final Sprint",
              tasks: [{ id: "t1", title: "Ship web UI", owner: "Ka Pui", due_date: null }],
              events: [
                {
                  id: "e1",
                  title: "Demo day",
                  start: "2026-12-02T23:00:00Z",
                  end: "2026-12-03T00:15:00Z",
                },
              ],
              trello_list_id: listId,
              summary_folder: "/Apps/Kickoff/HW3",
            },
            destinations: [
              {
                provider: "trello",
                id: listId,
                label: "Kickoff / To Do",
                account_id: "trello-acc",
              },
              {
                provider: "calendar",
                id: "primary",
                label: "Primary calendar",
                account_id: "cal-acc",
              },
              {
                provider: "dropbox",
                id: "/Apps/Kickoff/HW3",
                label: "/Apps/Kickoff/HW3",
                account_id: "dbx-acc",
              },
            ],
            execution: null,
            updated_at: 1_764_700_010,
          }),
          { status: 201, headers: { "Content-Type": "application/json" } },
        );
      }

      if (url.endsWith(`/api/plans/${planId}/approval`) && method === "POST") {
        const rawBody =
          input instanceof Request
            ? await input.text()
            : typeof init?.body === "string"
              ? init.body
              : "";
        approvalPayloads.push(JSON.parse(rawBody));
        return new Response(
          JSON.stringify({
            plan_id: planId,
            revision: 2,
            digest: "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
            author: "user",
            approved: true,
            plan: {
              assignment_title: "HW3 Final Sprint",
              tasks: [{ id: "t1", title: "Ship web UI", owner: "Ka Pui", due_date: null }],
              events: [
                {
                  id: "e1",
                  title: "Demo day",
                  start: "2026-12-02T23:00:00Z",
                  end: "2026-12-03T00:15:00Z",
                },
              ],
              trello_list_id: listId,
              summary_folder: "/Apps/Kickoff/HW3",
            },
            destinations: [
              {
                provider: "trello",
                id: listId,
                label: "Kickoff / To Do",
                account_id: "trello-acc",
              },
              {
                provider: "calendar",
                id: "primary",
                label: "Primary calendar",
                account_id: "cal-acc",
              },
              {
                provider: "dropbox",
                id: "/Apps/Kickoff/HW3",
                label: "/Apps/Kickoff/HW3",
                account_id: "dbx-acc",
              },
            ],
            execution: null,
            updated_at: 1_764_700_020,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }

      if (url.includes(`/agent/runs/${runId}/plans/${planId}/publish`) && method === "POST") {
        return new Response(
          JSON.stringify({
            plan_id: planId,
            revision: 2,
            status: "succeeded",
            items: [
              {
                ref: "task:t1",
                kind: "issue",
                title: "Ship web UI",
                status: "created",
                external_id: "card123",
              },
              {
                ref: "event:e1",
                kind: "event",
                title: "Demo day",
                status: "created",
                external_id: "evt456",
              },
              {
                ref: "summary",
                kind: "summary",
                title: "kickoff-plan.md",
                status: "created",
                external_id: "/Apps/Kickoff/HW3/kickoff-plan.md",
              },
            ],
            leftovers: [],
            failure: null,
            summary: { id: "/Apps/Kickoff/HW3/kickoff-plan.md", markdown: "# HW3 Final Sprint" },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }

      throw new Error(`Unexpected live Scenario 1 fetch: ${method} ${url}`);
    });

    const user = userEvent.setup();
    renderApp("/", { previewMode: false });

    await user.click(await screen.findByRole("button", { name: /try an example/i }));
    await user.click(screen.getByRole("button", { name: /draft team plan/i }));

    expect(await screen.findByText("What day is the final demo?")).toBeInTheDocument();
    await user.type(screen.getByLabelText("Clarification answer"), "Wednesday Dec 2");
    await user.click(screen.getByRole("button", { name: /^send$/i }));

    expect(await screen.findByLabelText("Trello destination list")).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Trello destination list"), listId);
    await user.type(screen.getByLabelText("Dropbox summary folder"), "/Apps/Kickoff/HW3");

    const approveBox = screen.getByRole("checkbox", { name: /approve 1 trello tasks/i });
    const startField = screen.getByLabelText("Milestone 1 start time");
    expect(startField).toHaveValue("10:00");
    fireEvent.change(startField, { target: { value: "18:00" } });
    expect(approveBox).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Milestone 1 end time"), { target: { value: "19:15" } });
    expect(approveBox).toBeEnabled();
    await user.click(approveBox);

    await waitFor(() => {
      expect(revisions).toMatchObject([
        { plan: { events: [{ start: "2026-12-02T23:00:00Z", end: "2026-12-03T00:15:00Z" }] } },
      ]);
      expect(approvalPayloads).toEqual([
        {
          revision: 2,
          digest: "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
        },
      ]);
    });

    const publishButton = screen.getByRole("button", { name: /publish plan/i });
    expect(publishButton).toBeEnabled();
    await user.click(publishButton);

    expect(await screen.findByText("Your team plan is live")).toBeInTheDocument();
    expect(screen.getByText(/card123/)).toBeInTheDocument();
  });

  it("checks saved plan execution and resumes polling when publish times out or loses its response", async () => {
    const planId = "44444444-4444-4444-8444-444444444444";
    const runId = "55555555-5555-4555-8555-555555555555";
    const listId = "507f1f77bcf86cd799439011";
    let planGetCount = 0;

    const basePlanPayload = {
      plan_id: planId,
      revision: 1,
      digest: "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc",
      author: "user",
      approved: true,
      plan: {
        assignment_title: "Timeout Recovery Sprint",
        tasks: [{ id: "t1", title: "Verify recovery", owner: "Ka Pui", due_date: "2026-12-02" }],
        events: [],
        trello_list_id: listId,
        summary_folder: "/Apps/Kickoff/HW3",
      },
      destinations: [
        { provider: "trello", id: listId, label: "Kickoff / To Do", account_id: "trello-acc" },
        {
          provider: "dropbox",
          id: "/Apps/Kickoff/HW3",
          label: "/Apps/Kickoff/HW3",
          account_id: "dbx-acc",
        },
      ],
      updated_at: 1_764_700_100,
    };

    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = input instanceof Request ? input.url : String(input);
      const method = (
        input instanceof Request ? input.method : (init?.method ?? "GET")
      ).toUpperCase();

      if (url.includes("/api/auth/session")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              user: { id: "acct-live-1" },
              csrf_token: "csrf-recover-1",
              connections: [
                {
                  provider: "calendar",
                  status: "connected",
                  account_label: "a@nyu.edu",
                  target_label: "Primary",
                },
                {
                  provider: "trello",
                  status: "connected",
                  account_label: "@team5",
                  target_label: "Kickoff / To Do",
                },
                {
                  provider: "dropbox",
                  status: "connected",
                  account_label: "a@nyu.edu",
                  target_label: "/Apps/Kickoff",
                },
              ],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }

      if (url.endsWith("/api/plans") && method === "GET") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              plans: [
                {
                  plan_id: planId,
                  assignment_title: "Timeout Recovery Sprint",
                  revision: 1,
                  approved: true,
                  execution_status: null,
                  updated_at: 1_764_700_100,
                },
              ],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }

      if (url.includes("/api/destinations/trello/lists")) {
        return Promise.resolve(
          new Response(JSON.stringify({ lists: [{ id: listId, label: "Kickoff / To Do" }] }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }

      if (url.endsWith("/api/runs") && method === "POST") {
        return Promise.resolve(
          new Response(JSON.stringify({ run_id: runId }), {
            status: 201,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }

      if (url.includes(`/agent/runs/${runId}/plans/${planId}/publish`) && method === "POST") {
        // Simulate a 504 gateway timeout / dropped response after Track 2 already claimed publish.
        return Promise.reject(new TypeError("Failed to fetch"));
      }

      if (url.endsWith(`/api/plans/${planId}`) && method === "GET") {
        planGetCount += 1;
        if (planGetCount === 1) {
          return Promise.resolve(
            new Response(JSON.stringify({ ...basePlanPayload, execution: null }), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }),
          );
        }
        if (planGetCount === 2) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                ...basePlanPayload,
                execution: {
                  plan_id: planId,
                  revision: 1,
                  status: "running",
                  items: [
                    {
                      ref: "task:t1",
                      kind: "issue",
                      title: "Verify recovery",
                      status: "created",
                      external_id: "card999",
                    },
                    {
                      ref: "summary",
                      kind: "summary",
                      title: "kickoff-plan.md",
                      status: "pending",
                      external_id: null,
                    },
                  ],
                  leftovers: [],
                  failure: null,
                  summary: null,
                },
              }),
              { status: 200, headers: { "Content-Type": "application/json" } },
            ),
          );
        }
        return Promise.resolve(
          new Response(
            JSON.stringify({
              ...basePlanPayload,
              execution: {
                plan_id: planId,
                revision: 1,
                status: "succeeded",
                items: [
                  {
                    ref: "task:t1",
                    kind: "issue",
                    title: "Verify recovery",
                    status: "created",
                    external_id: "card999",
                  },
                  {
                    ref: "summary",
                    kind: "summary",
                    title: "kickoff-plan.md",
                    status: "created",
                    external_id: "/Apps/Kickoff/HW3/kickoff-plan.md",
                  },
                ],
                leftovers: [],
                failure: null,
                summary: {
                  id: "/Apps/Kickoff/HW3/kickoff-plan.md",
                  markdown: "# Timeout Recovery Sprint",
                },
              },
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }

      throw new Error(`Unexpected timeout recovery fetch: ${method} ${url}`);
    });

    const user = userEvent.setup();
    renderApp("/", { previewMode: false });

    const openButton = await screen.findByRole("button", { name: /^open$/i });
    await user.click(openButton);

    const publishButton = await screen.findByRole("button", { name: /publish plan/i });
    expect(publishButton).toBeEnabled();
    await user.click(publishButton);

    expect(
      await screen.findByText("Publishing your approved plan...", {}, { timeout: 2000 }),
    ).toBeInTheDocument();
    expect(
      await screen.findByText("Your team plan is live", {}, { timeout: 4000 }),
    ).toBeInTheDocument();
    expect(screen.getByText(/card999/)).toBeInTheDocument();
    expect(screen.queryByText(/could not reach the kickoff api/i)).not.toBeInTheDocument();
  });

  it("ignores stale publish-status responses after clicking New plan", async () => {
    const planId = "66666666-6666-4666-8666-666666666666";
    const runId = "77777777-7777-4777-8777-777777777777";
    const listId = "507f1f77bcf86cd799439011";
    let planGetCount = 0;
    let resolveInFlightRecovery: ((response: Response) => void) | null = null;

    const basePlanPayload = {
      plan_id: planId,
      revision: 1,
      digest: "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd",
      author: "user",
      approved: true,
      plan: {
        assignment_title: "Stale Poll Guard Sprint",
        tasks: [{ id: "t1", title: "Old task", owner: "Ka Pui", due_date: "2026-12-02" }],
        events: [],
        trello_list_id: listId,
        summary_folder: "/Apps/Kickoff/HW3",
      },
      destinations: [
        { provider: "trello", id: listId, label: "Kickoff / To Do", account_id: "trello-acc" },
        {
          provider: "dropbox",
          id: "/Apps/Kickoff/HW3",
          label: "/Apps/Kickoff/HW3",
          account_id: "dbx-acc",
        },
      ],
      updated_at: 1_764_700_200,
    };

    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = input instanceof Request ? input.url : String(input);
      const method = (
        input instanceof Request ? input.method : (init?.method ?? "GET")
      ).toUpperCase();

      if (url.includes("/api/auth/session")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              user: { id: "acct-live-1" },
              csrf_token: "csrf-stale-1",
              connections: [
                {
                  provider: "calendar",
                  status: "connected",
                  account_label: "a@nyu.edu",
                  target_label: "Primary",
                },
                {
                  provider: "trello",
                  status: "connected",
                  account_label: "@team5",
                  target_label: "Kickoff / To Do",
                },
                {
                  provider: "dropbox",
                  status: "connected",
                  account_label: "a@nyu.edu",
                  target_label: "/Apps/Kickoff",
                },
              ],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }

      if (url.endsWith("/api/plans") && method === "GET") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              plans: [
                {
                  plan_id: planId,
                  assignment_title: "Stale Poll Guard Sprint",
                  revision: 1,
                  approved: true,
                  execution_status: null,
                  updated_at: 1_764_700_200,
                },
              ],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }

      if (url.includes("/api/destinations/trello/lists")) {
        return Promise.resolve(
          new Response(JSON.stringify({ lists: [{ id: listId, label: "Kickoff / To Do" }] }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }

      if (url.endsWith("/api/runs") && method === "POST") {
        return Promise.resolve(
          new Response(JSON.stringify({ run_id: runId }), {
            status: 201,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }

      if (url.includes(`/agent/runs/${runId}/plans/${planId}/publish`) && method === "POST") {
        return Promise.reject(new TypeError("Failed to fetch"));
      }

      if (url.endsWith(`/api/plans/${planId}`) && method === "GET") {
        planGetCount += 1;
        if (planGetCount === 1) {
          return Promise.resolve(
            new Response(JSON.stringify({ ...basePlanPayload, execution: null }), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }),
          );
        }
        return new Promise<Response>((resolve) => {
          resolveInFlightRecovery = resolve;
        });
      }

      throw new Error(`Unexpected stale-guard fetch: ${method} ${url}`);
    });

    const user = userEvent.setup();
    renderApp("/", { previewMode: false });

    await user.click(await screen.findByRole("button", { name: /^open$/i }));
    await user.click(await screen.findByRole("button", { name: /publish plan/i }));

    await waitFor(() => {
      expect(resolveInFlightRecovery).not.toBeNull();
    });

    await user.click(screen.getByRole("button", { name: /new plan/i }));
    expect(
      await screen.findByText(/turn a group handout into a reviewed sprint/i),
    ).toBeInTheDocument();

    resolveInFlightRecovery!(
      new Response(
        JSON.stringify({
          ...basePlanPayload,
          execution: {
            plan_id: planId,
            revision: 1,
            status: "succeeded",
            items: [
              {
                ref: "task:t1",
                kind: "issue",
                title: "Old task",
                status: "created",
                external_id: "card-stale",
              },
            ],
            leftovers: [],
            failure: null,
            summary: { id: "/Apps/Kickoff/HW3/kickoff-plan.md", markdown: "# Old" },
          },
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );

    await waitFor(() => {
      expect(screen.getByText(/turn a group handout into a reviewed sprint/i)).toBeInTheDocument();
    });
    expect(screen.queryByText("Your team plan is live")).not.toBeInTheDocument();
    expect(screen.queryByText(/card-stale/)).not.toBeInTheDocument();
  });

  it("ignores previous turn progress when ambiguous draft recovery returns a different turn_id", async () => {
    const runId = "88888888-8888-4888-8888-888888888888";
    const firstTurnId = "11111111-1111-4111-8111-111111111111";
    let turnCalls = 0;

    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = input instanceof Request ? input.url : String(input);
      const method = (
        input instanceof Request ? input.method : (init?.method ?? "GET")
      ).toUpperCase();

      if (url.includes("/api/auth/session")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              user: { id: "acct-live-1" },
              csrf_token: "csrf-turn-check",
              connections: [
                {
                  provider: "calendar",
                  status: "connected",
                  account_label: "a@nyu.edu",
                  target_label: "Primary",
                },
                {
                  provider: "trello",
                  status: "connected",
                  account_label: "@team5",
                  target_label: "Kickoff / To Do",
                },
                {
                  provider: "dropbox",
                  status: "connected",
                  account_label: "a@nyu.edu",
                  target_label: "/Apps/Kickoff",
                },
              ],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }

      if (url.endsWith("/api/plans") && method === "GET") {
        return Promise.resolve(
          new Response(JSON.stringify({ plans: [] }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }

      if (url.endsWith("/api/trello/lists") && method === "GET") {
        return Promise.resolve(
          new Response(JSON.stringify({ lists: [] }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }

      if (url.endsWith("/api/runs") && method === "POST") {
        return Promise.resolve(
          new Response(JSON.stringify({ run_id: runId }), {
            status: 201,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }

      if (url.includes(`/agent/runs/${runId}/turns`) && method === "POST") {
        turnCalls += 1;
        if (turnCalls === 1) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                run_id: runId,
                turn_id: firstTurnId,
                status: "awaiting_input",
                message: "Which day is the demo?",
              }),
              { status: 200, headers: { "Content-Type": "application/json" } },
            ),
          );
        }
        return Promise.resolve(
          new Response(JSON.stringify({ detail: "Upstream timeout" }), {
            status: 504,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }

      if (url.endsWith(`/agent/runs/${runId}`) && method === "GET") {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              run_id: runId,
              turn_id: firstTurnId,
              status: "awaiting_approval",
              plan_id: "99999999-9999-4999-8999-999999999999",
              revision: 1,
              message: "Stale previous turn result",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }

      throw new Error(`Unexpected fetch in turn_id recovery test: ${method} ${url}`);
    });

    const user = userEvent.setup();
    renderApp("/", { previewMode: false });

    await user.click(await screen.findByRole("button", { name: /try an example/i }));
    await user.click(screen.getByRole("button", { name: /draft team plan/i }));

    expect(await screen.findByText("Which day is the demo?")).toBeInTheDocument();
    await user.type(screen.getByLabelText("Clarification answer"), "Friday Dec 4{Enter}");

    expect(await screen.findByText(/external service failed/i)).toBeInTheDocument();
    expect(screen.queryByText(/stale previous turn result/i)).not.toBeInTheDocument();
  });

  it("tells signed-out visitors to sign in up front and lets them switch to Demo workspace", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = input instanceof Request ? input.url : String(input);
      if (url.includes("/api/auth/session")) {
        return Promise.resolve(
          new Response(JSON.stringify({ detail: "Sign in required." }), {
            status: 401,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      throw new Error(`Unexpected fetch while signed out: ${url}`);
    });

    const user = userEvent.setup();
    renderApp("/", { previewMode: false });

    expect(await screen.findByText("Sign in to draft a team plan")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /sign in to draft/i })).toBeInTheDocument();
    expect(screen.queryByText(/you can draft now/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/session expired/i)).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /try demo/i }));
    expect(await screen.findByRole("button", { name: /draft team plan/i })).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("confirms before Try an example overwrites custom handout text", async () => {
    const user = userEvent.setup();
    renderApp("/", { previewMode: true });

    const textarea = await screen.findByLabelText(/assignment handout/i);
    await user.type(textarea, "My custom CS-UY 3943 sprint prompt");
    await user.click(screen.getByRole("button", { name: /try an example/i }));

    expect(await screen.findByText("Replace current handout?")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /^cancel$/i }));
    expect(textarea).toHaveValue("My custom CS-UY 3943 sprint prompt");

    await user.click(screen.getByRole("button", { name: /try an example/i }));
    await user.click(await screen.findByRole("button", { name: /load example/i }));
    expect(textarea).toHaveValue(SAMPLE_HANDOUT);
  });
});

describe("Upcoming screen (Scenario 2)", () => {
  it("reuses the chat run until it expires or the same user's session rotates", async () => {
    const messages: string[] = [];
    const chatPaths: string[] = [];
    let runs = 0;
    let csrfToken = "chat-csrf";
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = input instanceof Request ? input.url : String(input);
      const json = (data: unknown, status = 200) =>
        new Response(JSON.stringify(data), {
          status,
          headers: { "Content-Type": "application/json" },
        });
      if (url.endsWith("/api/auth/session")) {
        return json({ user: { id: "student" }, csrf_token: csrfToken, connections: [] });
      }
      if (url.includes("/api/progress/whats-left")) {
        return json({
          cutoff_date: "2026-12-01",
          question: "",
          summary: "Upcoming summary",
          items: [],
          unconfirmed: [],
          missing_providers: [],
          unavailable_providers: [],
        });
      }
      if (url.endsWith("/api/runs")) {
        runs += 1;
        return json({ run_id: `run-${runs}` });
      }
      if (url.endsWith("/chat")) {
        const request: unknown = JSON.parse(typeof init?.body === "string" ? init.body : "{}");
        if (
          typeof request !== "object" ||
          request === null ||
          !("message" in request) ||
          typeof request.message !== "string"
        ) {
          throw new Error("Expected a chat message");
        }
        messages.push(request.message);
        chatPaths.push(url);
        if (messages.length === 1) {
          return json({ status: "awaiting_input", message: "Which date should I check through?" });
        }
        if (messages.length === 3) {
          return json({ detail: "Run unavailable." }, 404);
        }
        const item = {
          id: "card-1",
          provider: "trello",
          title: "Review the draft",
          due_at: "2026-12-02",
          owner: null,
          url: null,
          plan_id: "plan-1",
          assignment_title: "Kickoff",
        };
        return json({
          status: "answered",
          message: "One item is confirmed. Trello could not confirm another item.",
          cutoff_date: "2026-12-02",
          items: [item],
          unconfirmed: [{ ...item, id: "card-2", title: "Check permissions" }],
          missing_providers: [],
          unavailable_providers: ["trello"],
        });
      }
      throw new Error(`Unexpected URL ${url}`);
    });

    const user = userEvent.setup();
    const { queryClient } = renderApp("/whats-left");
    await screen.findByText("Upcoming summary");
    await user.click(screen.getByRole("button", { name: /^ask agent$/i }));
    const input = await screen.findByRole("textbox", { name: /ask the agent/i });
    await user.type(input, "What’s left?");
    await user.click(screen.getByRole("button", { name: /^send$/i }));
    expect(await screen.findByText("Which date should I check through?")).toBeInTheDocument();
    await user.type(input, "2026-12-02");
    await user.click(screen.getByRole("button", { name: /^send$/i }));
    expect(await screen.findByText("Review the draft")).toBeInTheDocument();
    expect(screen.getByText("Unconfirmed in Trello")).toBeInTheDocument();
    expect(screen.getByText("Check permissions")).toBeInTheDocument();
    expect(messages).toEqual(["What’s left?", "2026-12-02"]);
    expect(runs).toBe(1);

    await user.type(input, "2026-12-03");
    await user.click(screen.getByRole("button", { name: /^send$/i }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(screen.queryByText("Review the draft")).not.toBeInTheDocument();
    expect(screen.queryByText("Check permissions")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^send$/i }));
    expect(await screen.findByText("Review the draft")).toBeInTheDocument();
    expect(runs).toBe(2);

    csrfToken = "rotated-csrf";
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: SESSION_QUERY_KEY });
    });
    await waitFor(() => expect(screen.queryByText("Review the draft")).not.toBeInTheDocument());
    const newInput = screen.getByRole("textbox", { name: /ask the agent/i });
    await user.type(newInput, "2026-12-04");
    await user.click(screen.getByRole("button", { name: /^send$/i }));
    expect(await screen.findByText("Review the draft")).toBeInTheDocument();
    expect(chatPaths).toEqual([
      "/agent/runs/run-1/chat",
      "/agent/runs/run-1/chat",
      "/agent/runs/run-1/chat",
      "/agent/runs/run-2/chat",
      "/agent/runs/run-3/chat",
    ]);
  });

  it("renders relative cutoff shortcuts, filters by tomorrow, and shows a clear empty state for an earlier cutoff", async () => {
    const user = userEvent.setup();
    const today = todayCalendarDay(getBrowserTimeZone());
    const tomorrow = addCalendarDays(today, 1);
    const nextWeek = addCalendarDays(today, 7);
    const earlier = addCalendarDays(today, -3);

    renderApp("/whats-left", { previewMode: true });

    expect(
      await screen.findByText(new RegExp(`3 items due on or before ${nextWeek}`, "i")),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^tomorrow$/i }));
    expect(
      await screen.findByText(new RegExp(`1 item due on or before ${tomorrow}`, "i")),
    ).toBeInTheDocument();

    const cutoff = screen.getByLabelText(/due by/i);
    await user.clear(cutoff);
    await user.type(cutoff, earlier);
    await user.click(screen.getByRole("button", { name: /^check$/i }));

    expect(
      await screen.findByText(new RegExp(`nothing is due on or before ${earlier}`, "i")),
    ).toBeInTheDocument();
  });

  it("parses live Track 2 snake_case progress, timezone, unconfirmed tasks, and provider outages", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = input instanceof Request ? input.url : String(input);
      if (url.includes("/api/auth/session")) {
        return Promise.resolve(
          new Response(JSON.stringify({ detail: "Sign in required." }), {
            status: 401,
            headers: { "Content-Type": "application/json" },
          }),
        );
      }
      if (url.includes("/api/progress/whats-left")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              cutoff_date: "2026-12-01",
              question: "What's left before Tuesday?",
              summary:
                "1 task left before Dec 1. Calendar could not be read right now; try again shortly.",
              items: [
                {
                  id: "card-1",
                  provider: "trello",
                  title: "Wire live endpoints",
                  due_at: "2026-12-01",
                  owner: "Ka Pui",
                  url: "https://trello.com/c/card-1",
                  plan_id: "11111111-1111-4111-8111-111111111111",
                  assignment_title: "HW3 Milestone 2",
                },
              ],
              unconfirmed: [
                {
                  id: "card-2",
                  provider: "trello",
                  title: "Old backlog card",
                  due_at: "2026-11-30",
                  owner: null,
                  url: "https://trello.com/c/card-2",
                  plan_id: "11111111-1111-4111-8111-111111111111",
                  assignment_title: "HW3 Milestone 2",
                },
              ],
              missing_providers: [],
              unavailable_providers: ["calendar"],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      throw new Error(`Unexpected fetch URL: ${url}`);
    });

    renderApp("/whats-left", { previewMode: false });

    expect(await screen.findByText("Wire live endpoints")).toBeInTheDocument();
    expect(screen.getByText("Dec 1")).toBeInTheDocument();
    expect(screen.getByText("Temporary provider issue")).toBeInTheDocument();
    expect(screen.queryByText("Some sources need reconnecting")).not.toBeInTheDocument();
    expect(screen.getByText(/could not verify in trello \(1\)/i)).toBeInTheDocument();
    expect(screen.getByText("Moved to another list or unreadable in Trello")).toBeInTheDocument();
    expect(screen.getByText("Old backlog card")).toBeInTheDocument();

    const progressCall = fetchMock.mock.calls.find(([arg]) => {
      const url = arg instanceof Request ? arg.url : String(arg);
      return url.includes("/api/progress/whats-left");
    });
    const reqUrl =
      progressCall?.[0] instanceof Request ? progressCall[0].url : String(progressCall?.[0] ?? "");
    expect(reqUrl).toContain("timezone=");
  });
});

describe("Account & connected apps screen (Level 4.1)", () => {
  it("displays safe OAuth callback notices and requires confirmation before disconnecting", async () => {
    window.history.replaceState({}, "", "/connections?provider=dropbox&result=cancelled");
    const user = userEvent.setup();
    renderApp("/connections", { previewMode: true });

    expect(await screen.findByText("Dropbox connection cancelled")).toBeInTheDocument();
    expect(screen.getByText(/kapui@nyu\.edu · \/Apps\/Kickoff/i)).toBeInTheDocument();

    const disconnectButtons = screen.getAllByRole("button", { name: /^disconnect$/i });
    await user.click(disconnectButtons[2]!);

    expect(await screen.findByText("Disconnect Dropbox?")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /disconnect app/i }));

    await waitFor(() => {
      expect(screen.getByText("Not connected")).toBeInTheDocument();
    });
  });

  it("immediately shows Continue with Google after Sign out (204) without a reload", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = input instanceof Request ? input.url : String(input);
      if (url.includes("/api/auth/session")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              user: { id: "acct-12345678-uuid" },
              csrf_token: "csrf-signout-1",
              connections: [
                {
                  provider: "calendar",
                  status: "connected",
                  account_label: "kapui@nyu.edu",
                  target_label: null,
                },
                {
                  provider: "trello",
                  status: "disconnected",
                  account_label: null,
                  target_label: null,
                },
                {
                  provider: "dropbox",
                  status: "disconnected",
                  account_label: null,
                  target_label: null,
                },
              ],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/auth/logout")) {
        return Promise.resolve(new Response(null, { status: 204 }));
      }
      throw new Error(`Unexpected fetch URL: ${url}`);
    });

    const user = userEvent.setup();
    renderApp("/connections", { previewMode: false });

    expect(await screen.findByText("Signed in with Google")).toBeInTheDocument();
    const signOutButton = screen.getByRole("button", { name: /^sign out$/i });
    await user.click(signOutButton);

    expect(
      await screen.findByRole("button", { name: /continue with google/i }),
    ).toBeInTheDocument();
    expect(screen.queryByText("Signed in with Google")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^sign out$/i })).not.toBeInTheDocument();

    const logoutCall = fetchMock.mock.calls.find(([arg]) => {
      const url = arg instanceof Request ? arg.url : String(arg);
      return url.endsWith("/api/auth/logout");
    });
    expect(logoutCall).toBeDefined();
    const logoutReq = logoutCall?.[0];
    if (!(logoutReq instanceof Request)) throw new Error("Expected Request instance");
    expect(logoutReq.headers.get("X-CSRF-Token")).toBe("csrf-signout-1");
  });

  it("immediately shows Continue with Google after Sign out everywhere (204) without a reload", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation((input) => {
      const url = input instanceof Request ? input.url : String(input);
      if (url.includes("/api/auth/session")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              user: { id: "acct-12345678-uuid" },
              csrf_token: "csrf-signout-all",
              connections: [
                {
                  provider: "calendar",
                  status: "disconnected",
                  account_label: null,
                  target_label: null,
                },
                {
                  provider: "trello",
                  status: "disconnected",
                  account_label: null,
                  target_label: null,
                },
                {
                  provider: "dropbox",
                  status: "disconnected",
                  account_label: null,
                  target_label: null,
                },
              ],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.includes("/api/auth/logout-all")) {
        return Promise.resolve(new Response(null, { status: 204 }));
      }
      throw new Error(`Unexpected fetch URL: ${url}`);
    });

    const user = userEvent.setup();
    renderApp("/connections", { previewMode: false });

    expect(await screen.findByText("Signed in with Google")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /sign out everywhere/i }));
    expect(await screen.findByText("Sign out on all devices?")).toBeInTheDocument();

    const confirmButtons = screen.getAllByRole("button", { name: /sign out everywhere/i });
    await user.click(confirmButtons[confirmButtons.length - 1]!);

    expect(
      await screen.findByRole("button", { name: /continue with google/i }),
    ).toBeInTheDocument();
    expect(screen.queryByText("Signed in with Google")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^sign out$/i })).not.toBeInTheDocument();

    const logoutAllCall = fetchMock.mock.calls.find(([arg]) => {
      const url = arg instanceof Request ? arg.url : String(arg);
      return url.endsWith("/api/auth/logout-all");
    });
    expect(logoutAllCall).toBeDefined();
  });
});
