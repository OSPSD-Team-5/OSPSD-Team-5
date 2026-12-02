import { useMutation } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useRef, useState, type FormEvent } from "react";

import { askAgentProgress, createAgentRun, KickoffApiError } from "@/api/client";
import type { WhatsLeftItem } from "@/api/types";
import { useAppContext } from "@/components/app-context";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { mapApiError } from "@/lib/errors";
import { formatDateTime, getBrowserTimeZone, safeExternalUrl } from "@/lib/utils";

function ProgressItems({ title, items }: { title: string; items: WhatsLeftItem[] }) {
  if (!items.length) return null;
  return (
    <section>
      <h2 className="text-foreground mb-2 text-sm font-semibold">{title}</h2>
      <ul className="divide-border divide-y">
        {items.map((item) => {
          const href = safeExternalUrl(item.url);
          return (
            <li key={`${item.provider}:${item.id}`} className="flex justify-between gap-3 py-2">
              {href ? (
                <a href={href} target="_blank" rel="noreferrer" className="underline">
                  {item.title}
                </a>
              ) : (
                <span>{item.title}</span>
              )}
              <span className="text-muted-foreground shrink-0">{formatDateTime(item.dueAt)}</span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

export function ProgressChatScreen({ onClose }: { onClose: () => void }) {
  const { session } = useAppContext();
  const [message, setMessage] = useState("");
  const runId = useRef<string | null>(null);
  const chat = useMutation({
    mutationFn: async (question: string) => {
      runId.current ??= await createAgentRun();
      return askAgentProgress({
        runId: runId.current,
        message: question,
        timezone: getBrowserTimeZone(),
      });
    },
    onSuccess: () => setMessage(""),
    onError: (error) => {
      if (!(error instanceof KickoffApiError)) return;
      const { code } = error.uiError;
      if (code === "not_found" || code === "unauthorized" || code === "access_denied") {
        runId.current = null;
      }
    },
  });
  const reply = chat.data;
  const error =
    chat.error instanceof KickoffApiError
      ? chat.error.uiError
      : chat.error
        ? mapApiError({ code: "unknown" })
        : null;

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!session.authenticated || chat.isPending || !message.trim()) return;
    chat.mutate(message.trim());
  }

  return (
    <section className="mx-auto flex w-full max-w-4xl flex-col gap-5 px-6 py-7 lg:px-8">
      <div className="flex items-center justify-between gap-3">
        <h1 className="text-foreground text-[22px] font-semibold">Ask what’s left</h1>
        <Button variant="outline" size="sm" onClick={onClose}>
          Back to Upcoming
        </Button>
      </div>
      {!session.authenticated ? (
        <p className="text-sm">
          Sign in to check your progress. <Link to="/connections">Open Connected apps</Link>
        </p>
      ) : (
        <form onSubmit={submit} className="flex items-end gap-3">
          <label className="flex min-w-0 flex-1 flex-col gap-1 text-sm">
            Ask the Agent
            <input
              className="border-border bg-surface h-9 rounded-lg border px-3"
              type="text"
              maxLength={500}
              value={message}
              onChange={(event) => setMessage(event.target.value)}
              placeholder="What’s left before YYYY-MM-DD?"
            />
          </label>
          <Button type="submit" disabled={chat.isPending || !message.trim()}>
            {chat.isPending ? "Checking…" : "Send"}
          </Button>
        </form>
      )}
      {error ? <Alert tone="destructive" title={error.title} description={error.guidance} /> : null}
      <div aria-live="polite" className="flex flex-col gap-4 text-sm">
        {reply?.status === "awaiting_input" ? <p>{reply.message}</p> : null}
        {reply?.status === "answered" ? (
          <>
            <p>{reply.result.summary}</p>
            <ProgressItems title="Confirmed" items={reply.result.items} />
            <ProgressItems title="Unconfirmed in Trello" items={reply.result.unconfirmed} />
          </>
        ) : null}
      </div>
    </section>
  );
}
