import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { setCsrfToken } from "@/api/client";
import { AppProvider } from "@/components/app-context";
import { router as appRouter } from "@/router";

function renderApp(initialPath: string, { previewMode = false } = {}) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const testRouter = createRouter({
    routeTree: appRouter.routeTree,
    history: createMemoryHistory({ initialEntries: [initialPath] }),
  });

  return render(
    <QueryClientProvider client={queryClient}>
      <AppProvider initialPreviewMode={previewMode}>
        <RouterProvider router={testRouter} />
      </AppProvider>
    </QueryClientProvider>,
  );
}

afterEach(() => {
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
});

describe("Upcoming screen (Scenario 2)", () => {
  it("renders deadline items grouped by day and shows a clear empty state for an earlier cutoff", async () => {
    const user = userEvent.setup();
    renderApp("/whats-left", { previewMode: true });

    expect(await screen.findByText(/3 items due on or before 2026-12-01/i)).toBeInTheDocument();

    const cutoff = screen.getByLabelText(/due by/i);
    await user.clear(cutoff);
    await user.type(cutoff, "2026-11-25");
    await user.click(screen.getByRole("button", { name: /^check$/i }));

    expect(await screen.findByText(/nothing is due on or before 2026-11-25/i)).toBeInTheDocument();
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
