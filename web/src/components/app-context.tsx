import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, useState, type ReactNode } from "react";

import { fetchSession, setCsrfToken } from "@/api/client";
import { PREVIEW_SESSION } from "@/api/preview-data";
import type { ConnectionStatus, ProviderId, SessionState } from "@/api/types";

export const SESSION_QUERY_KEY = ["kickoff", "session"] as const;

interface AppContextValue {
  previewMode: boolean;
  setPreviewMode: (enabled: boolean) => void;
  session: SessionState;
  sessionLoading: boolean;
  sessionError: boolean;
  refreshSession: () => Promise<void>;
  updatePreviewConnection: (provider: ProviderId, status: ConnectionStatus) => void;
  setPreviewSignedIn: (signedIn: boolean) => void;
  clearOnSignOut: () => void;
}

const EMPTY_SESSION: SessionState = {
  authenticated: false,
  user: null,
  csrfToken: null,
  connections: [
    { provider: "calendar", status: "disconnected", accountLabel: null, targetLabel: null },
    { provider: "trello", status: "disconnected", accountLabel: null, targetLabel: null },
    { provider: "dropbox", status: "disconnected", accountLabel: null, targetLabel: null },
  ],
};

const AppContext = createContext<AppContextValue | null>(null);

export function AppProvider({
  children,
  initialPreviewMode = false,
}: {
  children: ReactNode;
  initialPreviewMode?: boolean;
}) {
  const queryClient = useQueryClient();
  const [previewMode, setPreviewMode] = useState(initialPreviewMode);
  const [previewSession, setPreviewSession] = useState<SessionState>(PREVIEW_SESSION);

  const sessionQuery = useQuery({
    queryKey: SESSION_QUERY_KEY,
    queryFn: fetchSession,
    enabled: !previewMode,
    retry: false,
    staleTime: 30_000,
  });

  const session: SessionState = previewMode ? previewSession : (sessionQuery.data ?? EMPTY_SESSION);

  async function refreshSession(): Promise<void> {
    if (previewMode) return;
    await queryClient.invalidateQueries({ queryKey: SESSION_QUERY_KEY });
  }

  function updatePreviewConnection(provider: ProviderId, status: ConnectionStatus): void {
    setPreviewSession((current) => ({
      ...current,
      connections: current.connections.map((item) => {
        if (item.provider !== provider) return item;
        if (status === "disconnected") {
          return { ...item, status, accountLabel: null, targetLabel: null };
        }
        const defaults = PREVIEW_SESSION.connections.find((entry) => entry.provider === provider);
        return {
          ...item,
          status,
          accountLabel: item.accountLabel ?? defaults?.accountLabel ?? "student@nyu.edu",
          targetLabel: item.targetLabel ?? defaults?.targetLabel ?? null,
        };
      }),
    }));
  }

  function setPreviewSignedIn(signedIn: boolean): void {
    if (!signedIn) {
      setPreviewSession(EMPTY_SESSION);
      clearOnSignOut();
      return;
    }
    setPreviewSession(PREVIEW_SESSION);
  }

  function clearOnSignOut(): void {
    setCsrfToken(null);
    void queryClient.cancelQueries();
    queryClient.removeQueries({
      predicate: (query) =>
        !(
          Array.isArray(query.queryKey) &&
          query.queryKey[0] === SESSION_QUERY_KEY[0] &&
          query.queryKey[1] === SESSION_QUERY_KEY[1]
        ),
    });
    queryClient.setQueryData(SESSION_QUERY_KEY, EMPTY_SESSION);
  }

  return (
    <AppContext.Provider
      value={{
        previewMode,
        setPreviewMode,
        session,
        sessionLoading: !previewMode && sessionQuery.isPending,
        sessionError: !previewMode && sessionQuery.isError,
        refreshSession,
        updatePreviewConnection,
        setPreviewSignedIn,
        clearOnSignOut,
      }}
    >
      {children}
    </AppContext.Provider>
  );
}

export function useAppContext(): AppContextValue {
  const value = useContext(AppContext);
  if (!value) throw new Error("useAppContext must be used inside AppProvider");
  return value;
}
