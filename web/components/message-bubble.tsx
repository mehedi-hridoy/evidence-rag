"use client";

import Link from "next/link";
import { memo, useCallback } from "react";
import { AlertTriangle, SearchX } from "lucide-react";
import { isAbstain, type ChatMessage, type Source } from "@/lib/chat-model";
import { traceHref } from "@/lib/routes";
import { cn } from "@/lib/utils";
import { MarkdownText } from "@/components/markdown-text";

/** Memoized: finished messages keep their object identity, so only the streaming one re-renders. */
export const MessageBubble = memo(function MessageBubble({
  m,
  activeMarker,
  onOpenSource,
}: {
  m: ChatMessage;
  activeMarker: string | null;
  onOpenSource: (messageId: string, source: Source) => void;
}) {
  const abstain = isAbstain(m) && m.status !== "streaming";
  const open = useCallback((src: Source) => onOpenSource(m.id, src), [onOpenSource, m.id]);
  return (
    <div
      data-testid={`message-${m.role}`}
      className={cn(
        "max-w-[75%] rounded-lg px-3 py-2 text-sm",
        m.role === "user"
          ? "self-end whitespace-pre-wrap bg-neutral-900 text-white dark:bg-neutral-100 dark:text-neutral-900"
          : abstain
            ? "self-start border border-dashed border-amber-400 bg-amber-50 text-amber-950 dark:bg-amber-950/30 dark:text-amber-100"
            : "self-start bg-neutral-100 dark:bg-neutral-800",
      )}
    >
      {m.role === "user" ? (
        m.text
      ) : (
        <>
          {abstain && (
            <p className="mb-1 flex items-center gap-1 text-xs font-semibold">
              <SearchX className="h-3.5 w-3.5" /> Not found in your documents
            </p>
          )}
          {m.text ? (
            <MarkdownText
              text={m.text}
              sources={m.sources}
              activeMarker={activeMarker}
              onOpenSource={open}
            />
          ) : m.status === "streaming" ? (
            <span className="inline-block h-3 w-24 animate-pulse rounded bg-neutral-300 dark:bg-neutral-600" aria-label="Generating" />
          ) : null}
          {m.unsupported.length > 0 && (
            <ul
              data-testid="unsupported"
              className="mt-2 border-t border-amber-300 pt-1 text-xs text-amber-800 dark:text-amber-300"
            >
              {m.unsupported.map((r) => (
                <li key={`${r.start}:${r.end}`} className="flex gap-1">
                  <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />
                  <span
                    data-testid="flagged"
                    title={r.verdict ?? "unsupported"}
                    className="underline decoration-dotted underline-offset-2"
                  >
                    {m.text.slice(r.start, r.end).trim()}
                  </span>
                </li>
              ))}
            </ul>
          )}
          {m.status === "cancelled" && <em className="block text-xs opacity-70">Stopped</em>}
          {m.status === "failed" && (
            <span role="alert" className="mt-1 block text-xs text-red-600">
              {m.error?.message ?? "Generation failed"}
              {m.error?.retryable ? " You can try again." : ""}
            </span>
          )}
          {m.traceId && (
            <Link href={traceHref(m.traceId)} className="mt-1 block text-xs text-neutral-500 underline">
              Trace
            </Link>
          )}
        </>
      )}
    </div>
  );
});

export interface ActiveSource {
  messageId: string;
  source: Source;
}

export function Thread({
  messages,
  active,
  onOpenSource,
}: {
  messages: ChatMessage[];
  active: ActiveSource | null;
  onOpenSource: (messageId: string, source: Source) => void;
}) {
  return (
    <>
      {messages.map((m) => (
        <MessageBubble
          key={m.id}
          m={m}
          activeMarker={active?.messageId === m.id ? active.source.marker : null}
          onOpenSource={onOpenSource}
        />
      ))}
    </>
  );
}
