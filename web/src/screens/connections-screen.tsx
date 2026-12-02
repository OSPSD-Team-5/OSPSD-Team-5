import { LogOut, RefreshCw, ShieldCheck, UserCheck } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { disconnectProvider, KickoffApiError, logoutSession } from "@/api/client";
import type { ConnectionStatus, ProviderId } from "@/api/types";
import { useAppContext } from "@/components/app-context";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/dialog";
import { cn, getInitials } from "@/lib/utils";

const PROVIDER_META: Record<
  ProviderId,
  {
    name: string;
    scopeNote: string;
    dot: string;
    revokeUrl: string;
  }
> = {
  calendar: {
    name: "Google Calendar",
    scopeNote: "Create milestones and check upcoming deadlines on your calendar.",
    dot: "bg-calendar",
    revokeUrl: "https://myaccount.google.com/permissions",
  },
  trello: {
    name: "Trello",
    scopeNote: "Create cards in your selected list and read open tasks.",
    dot: "bg-trello",
    revokeUrl: "https://id.atlassian.com/manage-profile/apps",
  },
  dropbox: {
    name: "Dropbox",
    scopeNote: "Store your handout and approved Markdown plan in /Apps/Kickoff.",
    dot: "bg-dropbox",
    revokeUrl: "https://www.dropbox.com/account/connected_apps",
  },
};

const PROVIDER_ORDER: ProviderId[] = ["calendar", "trello", "dropbox"];

function readCallbackBanner(): {
  tone: "success" | "warning" | "destructive";
  title: string;
  description: string;
} | null {
  if (typeof window === "undefined") return null;
  const params = new URLSearchParams(window.location.search);
  const provider = params.get("provider");
  const result = params.get("result");
  if (!provider || !result) return null;
  if (provider !== "calendar" && provider !== "trello" && provider !== "dropbox") return null;

  const name = PROVIDER_META[provider].name;
  if (result === "connected") {
    return {
      tone: "success",
      title: `${name} connected`,
      description: "Kickoff can now use your connected account when you approve a plan.",
    };
  }
  if (result === "cancelled") {
    return {
      tone: "warning",
      title: `${name} connection cancelled`,
      description: "No permission was changed. Connect again whenever you are ready.",
    };
  }
  if (result === "error") {
    return {
      tone: "destructive",
      title: `Could not connect ${name}`,
      description: "The authorization attempt expired or failed. Start a fresh connection below.",
    };
  }
  return null;
}

function statusBadge(status: ConnectionStatus) {
  if (status === "connected") return <Badge tone="success">Connected</Badge>;
  if (status === "reconnect_required") return <Badge tone="warning">Reconnect required</Badge>;
  return <Badge tone="neutral">Not connected</Badge>;
}

export function ConnectionsScreen() {
  const {
    previewMode,
    session,
    refreshSession,
    updatePreviewConnection,
    setPreviewSignedIn,
    clearOnSignOut,
  } = useAppContext();

  const [callbackBanner] = useState(readCallbackBanner);
  const [disconnectTarget, setDisconnectTarget] = useState<ProviderId | null>(null);
  const [unconfirmedRevocation, setUnconfirmedRevocation] = useState<ProviderId | null>(null);
  const [logoutAllOpen, setLogoutAllOpen] = useState(false);
  const [busy, setBusy] = useState(false);

  function handleConnect(provider: ProviderId) {
    if (previewMode) {
      updatePreviewConnection(provider, "connected");
      toast.success(`Connected ${PROVIDER_META[provider].name} in demo workspace.`);
      return;
    }
    window.location.assign(`/api/connections/${provider}/start`);
  }

  function handleSignIn() {
    if (previewMode) {
      setPreviewSignedIn(true);
      toast.success("Signed in to demo workspace.");
      return;
    }
    window.location.assign("/api/auth/google/start");
  }

  async function confirmDisconnect() {
    if (!disconnectTarget) return;
    const target = disconnectTarget;
    setBusy(true);
    try {
      if (previewMode) {
        updatePreviewConnection(target, "disconnected");
      } else {
        const res = await disconnectProvider(target);
        if (res.providerRevocation === "unconfirmed") {
          setUnconfirmedRevocation(target);
        }
        await refreshSession();
      }
      toast.success(`Disconnected ${PROVIDER_META[target].name}.`);
      setDisconnectTarget(null);
    } catch (err) {
      toast.error(err instanceof KickoffApiError ? err.uiError.title : "Could not disconnect app.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSignOut(everywhere: boolean) {
    setBusy(true);
    try {
      if (previewMode) {
        setPreviewSignedIn(false);
      } else {
        await logoutSession(everywhere);
        clearOnSignOut();
      }
      setLogoutAllOpen(false);
      toast.success(everywhere ? "Signed out on all devices." : "Signed out.");
    } catch (err) {
      toast.error(err instanceof KickoffApiError ? err.uiError.title : "Could not sign out.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-1 flex-col">
      <div className="border-border/80 flex h-13 items-center justify-between border-b px-6 lg:px-8">
        <div className="flex items-center gap-2">
          <span className="text-foreground text-[13px] font-semibold">Connected apps</span>
          <span className="text-muted-foreground text-xs">Per-user OAuth &amp; sessions</span>
        </div>
        <Button variant="ghost" size="sm" onClick={() => void refreshSession()}>
          <RefreshCw />
          Refresh
        </Button>
      </div>

      <div className="flex-1 overflow-y-auto px-6 py-7 lg:px-8">
        <div className="mx-auto flex max-w-3xl flex-col gap-8">
          <div className="flex flex-col gap-1">
            <h1 className="text-foreground text-[22px] font-semibold tracking-[-0.025em]">
              Account &amp; connected apps
            </h1>
            <p className="text-muted-foreground text-[13.5px]">
              Sign-in identifies your Kickoff account. Calendar, Trello, and Dropbox are each
              connected separately and encrypted on the server.
            </p>
          </div>

          {callbackBanner ? (
            <Alert
              tone={callbackBanner.tone}
              title={callbackBanner.title}
              description={callbackBanner.description}
            />
          ) : null}

          {unconfirmedRevocation ? (
            <Alert
              tone="warning"
              title={`${PROVIDER_META[unconfirmedRevocation].name} removed locally`}
              description="Kickoff deleted your local credentials, but could not confirm revocation with the provider. Remove Kickoff directly in your provider's connected-app settings."
              action={
                <a
                  href={PROVIDER_META[unconfirmedRevocation].revokeUrl}
                  target="_blank"
                  rel="noreferrer noopener"
                  className="text-foreground hover:text-primary text-xs font-medium underline underline-offset-2"
                >
                  Open provider settings
                </a>
              }
            />
          ) : null}

          {/* Section 1: Kickoff Session */}
          <section aria-label="Kickoff session" className="flex flex-col gap-3">
            <h2 className="text-muted-foreground text-xs font-semibold tracking-wide uppercase">
              Session
            </h2>

            <div className="border-border flex flex-wrap items-center justify-between gap-4 border-y py-4">
              {session.authenticated && session.user ? (
                <>
                  <div className="flex items-center gap-3">
                    <span className="bg-foreground text-surface flex size-9 items-center justify-center rounded-full text-xs font-semibold">
                      {session.user.email ? (
                        getInitials(session.user.displayName)
                      ) : (
                        <UserCheck className="size-4" />
                      )}
                    </span>
                    <div>
                      <p className="text-foreground text-sm font-semibold">
                        {session.user.email ? session.user.displayName : "Signed in with Google"}
                      </p>
                      <p className="text-muted-foreground text-xs">
                        {session.user.email
                          ? `${session.user.email} · Signed in with Google`
                          : `Kickoff account ${session.user.id.slice(0, 8)}`}
                      </p>
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={busy}
                      onClick={() => void handleSignOut(false)}
                    >
                      <LogOut />
                      Sign out
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      disabled={busy}
                      onClick={() => setLogoutAllOpen(true)}
                    >
                      Sign out everywhere
                    </Button>
                  </div>
                </>
              ) : (
                <>
                  <div>
                    <p className="text-foreground text-sm font-semibold">Not signed in</p>
                    <p className="text-muted-foreground text-xs">
                      Sign in with Google to connect apps and publish approved plans.
                    </p>
                  </div>
                  <Button size="md" onClick={handleSignIn}>
                    Continue with Google
                  </Button>
                </>
              )}
            </div>
          </section>

          {/* Section 2: Connected Apps */}
          <section aria-label="Provider connections" className="flex flex-col gap-3">
            <h2 className="text-muted-foreground text-xs font-semibold tracking-wide uppercase">
              Integrations
            </h2>

            <div className="border-border divide-border/80 divide-y border-y">
              {PROVIDER_ORDER.map((provider) => {
                const meta = PROVIDER_META[provider];
                const entry = session.connections.find((item) => item.provider === provider);
                const status: ConnectionStatus = entry?.status ?? "disconnected";

                return (
                  <div
                    key={provider}
                    className="flex flex-wrap items-center justify-between gap-4 py-4"
                  >
                    <div className="flex min-w-0 flex-1 items-start gap-3">
                      <span
                        className={cn(
                          "mt-1.5 size-2.5 shrink-0 rounded-full",
                          status === "connected"
                            ? meta.dot
                            : status === "reconnect_required"
                              ? "bg-warning"
                              : "bg-border-strong",
                        )}
                      />
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <p className="text-foreground text-[14px] font-semibold">{meta.name}</p>
                          {statusBadge(status)}
                        </div>
                        <p className="text-muted-foreground mt-0.5 text-xs">{meta.scopeNote}</p>
                        {status === "connected" && (entry?.accountLabel || entry?.targetLabel) ? (
                          <p className="text-foreground/85 mt-1 font-mono text-[11.5px]">
                            {[entry.accountLabel, entry.targetLabel].filter(Boolean).join(" · ")}
                          </p>
                        ) : null}
                      </div>
                    </div>

                    <div className="flex shrink-0 items-center gap-2">
                      {status === "connected" ? (
                        <Button
                          variant="outline"
                          size="sm"
                          disabled={!session.authenticated || busy}
                          onClick={() => setDisconnectTarget(provider)}
                        >
                          Disconnect
                        </Button>
                      ) : (
                        <Button
                          variant={status === "reconnect_required" ? "primary" : "outline"}
                          size="sm"
                          disabled={!session.authenticated || busy}
                          onClick={() => handleConnect(provider)}
                        >
                          {status === "reconnect_required" ? "Reconnect" : "Connect"}
                        </Button>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          </section>

          <div className="text-muted-foreground flex items-start gap-2.5 text-xs leading-relaxed">
            <ShieldCheck className="text-primary mt-0.5 size-4 shrink-0" />
            <p>
              Tokens stay on the server in encrypted storage and are never sent to your browser or
              to the AI model. Signing out immediately revokes your server-side session and clears
              all in-memory client state.
            </p>
          </div>
        </div>
      </div>

      <ConfirmDialog
        open={disconnectTarget !== null}
        onOpenChange={(open) => {
          if (!open) setDisconnectTarget(null);
        }}
        title={disconnectTarget ? `Disconnect ${PROVIDER_META[disconnectTarget].name}?` : ""}
        description="Kickoff will stop using this account immediately and remove stored credentials. Items already created in your account stay untouched."
        confirmLabel="Disconnect app"
        confirmTone="destructive"
        busy={busy}
        onConfirm={() => void confirmDisconnect()}
      />

      <ConfirmDialog
        open={logoutAllOpen}
        onOpenChange={setLogoutAllOpen}
        title="Sign out on all devices?"
        description="Every active Kickoff session for your account will end immediately. Your saved plans and connected apps remain intact when you sign in again."
        confirmLabel="Sign out everywhere"
        confirmTone="destructive"
        busy={busy}
        onConfirm={() => void handleSignOut(true)}
      />
    </div>
  );
}
