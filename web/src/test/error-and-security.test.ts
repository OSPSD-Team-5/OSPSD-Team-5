import { afterEach, describe, expect, it, vi } from "vitest";

import { disconnectProvider, fetchSession, setCsrfToken } from "@/api/client";
import { buildPreviewDraft, buildPreviewWhatsLeft } from "@/api/preview-data";
import { mapApiError } from "@/lib/errors";
import { computePlanRevision } from "@/lib/plan-revision";
import {
  addCalendarDays,
  calendarDayKey,
  localTimeToIso,
  formatDateTime,
  formatDuration,
  formatShortCutoffLabel,
  normalizeSummaryFolder,
  safeExternalUrl,
  localTimeParts,
  todayCalendarDay,
} from "@/lib/utils";

afterEach(() => {
  vi.restoreAllMocks();
  setCsrfToken(null);
});

describe("safeExternalUrl", () => {
  it("allows normalized https URLs", () => {
    expect(safeExternalUrl("https://trello.com/c/abc123")).toBe("https://trello.com/c/abc123");
  });

  it("rejects javascript, data, http, and malformed URLs", () => {
    expect(safeExternalUrl("javascript:alert(1)")).toBeNull();
    expect(safeExternalUrl("data:text/html,<script>alert(1)</script>")).toBeNull();
    expect(safeExternalUrl("http://example.com/insecure")).toBeNull();
    expect(safeExternalUrl("not a url")).toBeNull();
    expect(safeExternalUrl(null)).toBeNull();
  });
});

describe("Local date/time helpers", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
  });
  it("round-trips ISO timestamps cleanly through human date and time pickers", () => {
    vi.stubEnv("TZ", "America/New_York");
    expect(localTimeToIso("2026-12-15", "18:00")).toBe("2026-12-15T23:00:00Z");
    expect(localTimeToIso("2026-07-15", "18:00")).toBe("2026-07-15T22:00:00Z");
    expect(localTimeToIso("2026-03-08", "02:30")).toBe("");
    expect(localTimeToIso("", "18:00")).toBe("");
    expect(localTimeToIso("2026-02-30", "12:00")).toBe("");
    expect(localTimeParts("2026-12-16T04:30:00Z")).toEqual({ date: "2026-12-15", time: "23:30" });
    const parts = localTimeParts("2026-11-29T20:45:00Z");
    expect(parts).toEqual({ date: "2026-11-29", time: "15:45" });
    expect(localTimeToIso(parts.date, parts.time)).toBe("2026-11-29T20:45:00Z");
    expect(formatDuration("2026-11-29T20:00:00Z", "2026-11-29T20:45:00Z")).toBe("45 min");
    expect(formatDuration("2026-11-29T20:45:00Z", "2026-11-29T20:00:00Z")).toBeNull();
  });

  it("uses the local cutoff for preview items east of UTC", () => {
    vi.stubEnv("TZ", "Asia/Hong_Kong");
    const preview = buildPreviewWhatsLeft("2026-12-16", "", "2026-12-15");
    expect(preview.items.map((item) => item.dueAt)).toEqual(["2026-12-16T15:59:00Z"]);
  });

  it("keeps date-only YYYY-MM-DD strings pinned to the same calendar day", () => {
    expect(formatDateTime("2026-12-01")).toBe("Dec 1");
    expect(calendarDayKey("2026-12-01", "America/New_York")).toBe("2026-12-01");
    expect(calendarDayKey("2026-12-01T01:00:00Z", "America/New_York")).toBe("2026-11-30");
    expect(todayCalendarDay("America/New_York", new Date("2026-12-09T03:00:00Z"))).toBe(
      "2026-12-08",
    );
    expect(addCalendarDays("2026-12-30", 3)).toBe("2027-01-02");
    expect(formatShortCutoffLabel("2026-12-10")).toBe("Thu Dec 10");
    expect(normalizeSummaryFolder(" /Apps/Kickoff/ ")).toBe("/Apps/Kickoff");
    expect(normalizeSummaryFolder("Apps/Kickoff/")).toBe("/Apps/Kickoff");
  });
});

describe("mapApiError", () => {
  it("maps workflow errors with leftovers and blocks automatic retry", () => {
    const mapped = mapApiError({
      code: "provider_error",
      step: "summary",
      retryable: true,
      leftovers: [
        { kind: "issue", id: "T4-123", state: "created" },
        { kind: "event", id: "evt-1", state: "created" },
        { kind: "summary", id: null, state: "uncertain", path: "/ospsd/summary.md" },
      ],
      httpStatus: 502,
    });

    expect(mapped.title).toContain("Dropbox summary");
    expect(mapped.retryable).toBe(false);
    expect(mapped.leftovers).toHaveLength(3);
    expect(mapped.guidance).toContain("Do not resend automatically");
  });

  it("maps 401 to unauthorized and reconnect_required to the affected vertical", () => {
    const unauth = mapApiError({ httpStatus: 401 });
    expect(unauth.code).toBe("unauthorized");
    expect(unauth.title).toBe("Sign in required");
    expect(unauth.guidance).toContain("Connected apps");

    const reconnect = mapApiError({
      code: "reconnect_required",
      step: "event",
      httpStatus: 403,
    });
    expect(reconnect.reconnectProvider).toBe("calendar");
  });

  it("maps Track 2 approval, destination, uncertainty, and session-ended codes", () => {
    expect(mapApiError({ code: "approval_required", httpStatus: 409 }).title).toContain(
      "Approval needed",
    );
    expect(
      mapApiError({ code: "destination_required", step: "summary", httpStatus: 409 }).title,
    ).toContain("Dropbox summary");
    expect(
      mapApiError({ code: "destination_unavailable", step: "issue", httpStatus: 409 })
        .reconnectProvider,
    ).toBe("trello");
    expect(mapApiError({ code: "provider_uncertain" }).code).toBe("provider_uncertain");
    expect(mapApiError({ code: "session_ended" }).code).toBe("session_ended");
    expect(mapApiError({ httpStatus: 409 }).code).toBe("conflict");
    expect(mapApiError({ httpStatus: 429 }).code).toBe("rate_limited");
  });
});

describe("computePlanRevision", () => {
  it("changes deterministically whenever any field is edited", () => {
    const plan = buildPreviewDraft("HW3 handout", ["Ka Pui", "Jim"]);
    const first = computePlanRevision(plan);
    const same = computePlanRevision({ ...plan, tasks: [...plan.tasks] });
    expect(same).toBe(first);

    const edited = {
      ...plan,
      tasks: plan.tasks.map((task, idx) =>
        idx === 0 ? { ...task, title: `${task.title} (edited)` } : task,
      ),
    };
    expect(computePlanRevision(edited)).not.toBe(first);
    expect(computePlanRevision({ ...plan, trelloListId: "507f1f77bcf86cd799439011" })).not.toBe(
      first,
    );
  });
});

describe("Track 3 session and disconnect parsing", () => {
  it("uses a neutral sign-in label for openid-only users and parses provider_revocation", async () => {
    vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            user: { id: "usr-uuid-1234" },
            csrf_token: "csrf-live-token",
            connections: [
              {
                provider: "dropbox",
                status: "connected",
                account_label: "dropbox-only@example.com",
                target_label: null,
              },
            ],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ status: "disconnected", provider_revocation: "unconfirmed" }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      );

    const session = await fetchSession();
    expect(session.authenticated).toBe(true);
    expect(session.user?.id).toBe("usr-uuid-1234");
    expect(session.user?.displayName).toBe("Signed in");
    expect(session.user?.email).toBe("");
    expect(session.connections[0]?.accountLabel).toBe("dropbox-only@example.com");

    const disconnected = await disconnectProvider("dropbox");
    expect(disconnected.providerRevocation).toBe("unconfirmed");
  });

  it("treats 401 from /api/auth/session as cleanly signed out without throwing", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: "Sign in required." }), {
        status: 401,
        headers: { "Content-Type": "application/json" },
      }),
    );

    const session = await fetchSession();
    expect(session.authenticated).toBe(false);
    expect(session.user).toBeNull();
    expect(session.csrfToken).toBeNull();
  });
});
