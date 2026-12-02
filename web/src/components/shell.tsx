import { Link, Outlet, useRouterState } from "@tanstack/react-router";
import { CalendarCheck2, Clock, FileText, Plug, UserCheck } from "lucide-react";
import { Toaster } from "sonner";

import { useAppContext } from "@/components/app-context";
import { cn, getInitials } from "@/lib/utils";

const NAV_ITEMS = [
  { to: "/", label: "Plan desk", shortLabel: "Plan", icon: FileText },
  { to: "/whats-left", label: "Upcoming", shortLabel: "Upcoming", icon: Clock },
  { to: "/connections", label: "Connected apps", shortLabel: "Apps", icon: Plug },
] as const;

const PROVIDER_SUMMARY = [
  { id: "trello" as const, label: "Trello", dot: "bg-trello" },
  { id: "calendar" as const, label: "Calendar", dot: "bg-calendar" },
  { id: "dropbox" as const, label: "Dropbox", dot: "bg-dropbox" },
];

export function AppShell() {
  const pathname = useRouterState({ select: (state) => state.location.pathname });
  const { previewMode, setPreviewMode, session, sessionError } = useAppContext();

  const connectedCount = session.connections.filter((item) => item.status === "connected").length;
  const needsReconnect = session.connections.some((item) => item.status === "reconnect_required");

  return (
    <div className="bg-background text-foreground flex min-h-dvh flex-col lg:flex-row">
      {/* Desktop product sidebar (Direction A workspace rail) */}
      <aside className="bg-rail border-border hidden w-56 shrink-0 flex-col border-r lg:sticky lg:top-0 lg:flex lg:h-dvh">
        <div className="border-border/80 flex h-13 items-center justify-between border-b px-4">
          <Link
            to="/"
            className="text-foreground flex items-center gap-2 text-[14px] font-semibold tracking-tight"
          >
            <span className="bg-primary text-primary-foreground flex size-6 items-center justify-center rounded-md">
              <CalendarCheck2 className="size-3.5" strokeWidth={2.2} />
            </span>
            <span>Kickoff</span>
          </Link>
          <span className="text-muted-foreground bg-muted/80 rounded px-1.5 py-0.5 font-mono text-[10px] font-medium">
            Team 5
          </span>
        </div>

        <nav
          aria-label="Primary"
          className="flex flex-1 flex-col gap-5 overflow-y-auto px-2.5 py-4"
        >
          <div className="flex flex-col gap-0.5">
            {NAV_ITEMS.map(({ to, label, icon: Icon }) => {
              const active = to === "/" ? pathname === "/" : pathname.startsWith(to);
              return (
                <Link
                  key={to}
                  to={to}
                  aria-current={active ? "page" : undefined}
                  className={cn(
                    "group flex items-center justify-between rounded-md px-2.5 py-1.5 text-[13px] font-medium transition-colors duration-150",
                    active
                      ? "bg-muted text-foreground"
                      : "text-muted-foreground hover:bg-surface-subtle hover:text-foreground",
                  )}
                >
                  <span className="flex items-center gap-2">
                    <Icon
                      className={cn(
                        "size-3.5 shrink-0",
                        active
                          ? "text-foreground"
                          : "text-muted-foreground group-hover:text-foreground",
                      )}
                      strokeWidth={1.8}
                    />
                    <span>{label}</span>
                  </span>
                  {to === "/connections" ? (
                    <span
                      className={cn(
                        "font-mono text-[11px] tabular-nums",
                        needsReconnect
                          ? "text-warning font-semibold"
                          : connectedCount === 3
                            ? "text-primary"
                            : "text-muted-foreground",
                      )}
                    >
                      {needsReconnect ? "!" : `${connectedCount}/3`}
                    </span>
                  ) : null}
                </Link>
              );
            })}
          </div>

          <div className="border-border/75 flex flex-col gap-2 border-t pt-4">
            <p className="text-muted-foreground px-2.5 text-[11px] font-medium tracking-wide uppercase">
              Integrations
            </p>
            <div className="flex flex-col gap-1 px-2.5">
              {PROVIDER_SUMMARY.map((provider) => {
                const entry = session.connections.find((c) => c.provider === provider.id);
                const status = entry?.status ?? "disconnected";
                return (
                  <Link
                    key={provider.id}
                    to="/connections"
                    className="hover:text-foreground flex items-center justify-between py-1 text-xs transition-colors"
                  >
                    <span className="text-foreground/85 flex items-center gap-2">
                      <span
                        className={cn(
                          "size-1.5 rounded-full",
                          status === "connected"
                            ? provider.dot
                            : status === "reconnect_required"
                              ? "bg-warning"
                              : "bg-border-strong",
                        )}
                      />
                      <span>{provider.label}</span>
                    </span>
                    <span className="text-muted-foreground max-w-24 truncate text-[11px]">
                      {status === "connected"
                        ? (entry?.targetLabel ?? "Ready")
                        : status === "reconnect_required"
                          ? "Reconnect"
                          : "Off"}
                    </span>
                  </Link>
                );
              })}
            </div>
          </div>
        </nav>

        <div className="border-border/80 flex flex-col gap-2.5 border-t px-3 py-3">
          <Link
            to="/connections"
            className="hover:bg-surface-subtle -mx-1 flex items-center gap-2.5 rounded-md px-1.5 py-1 transition-colors"
          >
            {session.authenticated && session.user ? (
              <>
                <span className="bg-foreground text-surface flex size-6.5 shrink-0 items-center justify-center rounded-full text-[11px] font-semibold">
                  {session.user.email ? (
                    getInitials(session.user.displayName)
                  ) : (
                    <UserCheck className="size-3.5" />
                  )}
                </span>
                <div className="min-w-0 flex-1">
                  <p className="text-foreground truncate text-xs font-medium">
                    {session.user.displayName}
                  </p>
                  <p className="text-muted-foreground truncate text-[11px]">
                    {session.user.email || `Kickoff session · ${connectedCount}/3 apps`}
                  </p>
                </div>
              </>
            ) : (
              <span className="text-primary text-xs font-medium">Sign in with Google</span>
            )}
          </Link>

          <div className="text-muted-foreground flex items-center justify-between gap-2 text-[11px]">
            <label className="hover:text-foreground inline-flex cursor-pointer items-center gap-1.5">
              <input
                type="checkbox"
                checked={previewMode}
                onChange={(event) => setPreviewMode(event.target.checked)}
                className="accent-primary size-3.5"
              />
              <span>Demo workspace</span>
            </label>
            {sessionError && !previewMode ? (
              <span className="text-warning font-medium">Offline</span>
            ) : null}
          </div>
        </div>
      </aside>

      {/* Mobile & tablet compact header */}
      <header className="border-border bg-rail/95 sticky top-0 z-30 border-b backdrop-blur-md lg:hidden">
        <div className="flex items-center justify-between gap-3 px-4 py-2.5">
          <Link
            to="/"
            className="text-foreground flex items-center gap-2 text-sm font-semibold tracking-tight"
          >
            <span className="bg-primary text-primary-foreground flex size-6 items-center justify-center rounded-md">
              <CalendarCheck2 className="size-3.5" strokeWidth={2.2} />
            </span>
            <span>Kickoff</span>
          </Link>

          <div className="flex items-center gap-3">
            <label className="text-muted-foreground inline-flex cursor-pointer items-center gap-1.5 text-xs">
              <input
                type="checkbox"
                checked={previewMode}
                onChange={(event) => setPreviewMode(event.target.checked)}
                className="accent-primary size-3.5"
              />
              <span>Demo</span>
            </label>
            <Link
              to="/connections"
              className="border-border bg-surface text-foreground inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-xs font-medium"
            >
              <span
                className={cn(
                  "size-1.5 rounded-full",
                  needsReconnect
                    ? "bg-warning"
                    : connectedCount === 3
                      ? "bg-primary"
                      : "bg-border-strong",
                )}
              />
              <span>{needsReconnect ? "Reconnect" : `${connectedCount}/3`}</span>
            </Link>
          </div>
        </div>

        <nav
          aria-label="Mobile navigation"
          className="border-border/60 flex items-center gap-1 overflow-x-auto border-t px-3 py-1.5"
        >
          {NAV_ITEMS.map(({ to, shortLabel, icon: Icon }) => {
            const active = to === "/" ? pathname === "/" : pathname.startsWith(to);
            return (
              <Link
                key={to}
                to={to}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium whitespace-nowrap transition-colors",
                  active
                    ? "bg-muted text-foreground"
                    : "text-muted-foreground hover:bg-surface-subtle hover:text-foreground",
                )}
              >
                <Icon className="size-3.5 shrink-0" strokeWidth={1.8} />
                <span>{shortLabel}</span>
              </Link>
            );
          })}
        </nav>
      </header>

      <main className="@container flex min-w-0 flex-1 flex-col">
        <Outlet />
      </main>

      <Toaster position="top-right" offset={{ top: 56, right: 20 }} richColors closeButton />
    </div>
  );
}
