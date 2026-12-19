"use client";

import Link from "next/link";
import { memo, useCallback, useState } from "react";
import { AlertTriangle, ChevronLeft, ChevronRight, RefreshCw, SearchX } from "lucide-react";
import { listGenerations } from "@/lib/api";
import { fromApiMessage, isAbstain, type ChatMessage, type Source } from "@/lib/chat-model";
import { detectLang } from "@/lib/lang";
import { traceHref } from "@/lib/routes";
import { cn } from "@/lib/utils";
import { MarkdownText } from "@/components/markdown-text";

/**
 * Browse the generations kept by regenerate. `position` counts from the oldest (1) to the newest.
 * Returns the message itself until an older one is picked, and snaps back whenever the message's
 * own generation changes (a regenerate started or finished).
 */
function useOlderGeneration(m: ChatMessage) {
  const count = m.generationCount ?? 0;
  const key = `${m.generationId}:${count}`;
  const [st, setSt] = useState<{ key: string; list: ChatMessage[] | null; idx: number }>({
    key,
    list: null,
    idx: 0,
  });
  // A regenerate started or finished: drop the browsing state.
  const cur = st.key === key ? st : { key, list: null, idx: 0 };
  const { list, idx } = cur;
  const go = async (to: number) => {
    let items = list;
    if (!items) {
      try {
        const gens = await listGenerations(m.id);
        items = gens.map((g) =>
          fromApiMessage({
            id: m.id,
            seq: m.seq,
            role: "assistant",
            content: null,
            created_at: "",
            generation: g,
            generation_count: count,
          }),
        );
      } catch {
        return;
      }
    }
    setSt({ key, list: items, idx: Math.max(0, Math.min(items.length - 1, to)) });
  };
  const total = list?.length ?? count;
  return {
    view: list && idx > 0 ? list[idx] : m,
    position: total - idx,
    canOlder: idx < total - 1,
    canNewer: idx > 0,
    older: () => void go(idx + 1),
    newer: () => void go(idx - 1),
  };
}

/** Memoized: finished messages keep their object identity, so only the streaming one re-renders. */
export const MessageBubble = memo(function MessageBubble({
  m,
  activeMarker,
  onOpenSource,
  onRegenerate,
  regenerateDisabled = false,
}: {
  m: ChatMessage;
  activeMarker: string | null;
  onOpenSource: (messageId: string, source: Source) => void;
  /** Set only on the last assistant message. */
  onRegenerate?: (messageId: string) => void;
  regenerateDisabled?: boolean;
}) {
  const shown = useOlderGeneration(m);
  const view = shown.view;
  const abstain = isAbstain(view) && view.status !== "streaming";
  const open = useCallback((src: Source) => onOpenSource(m.id, src), [onOpenSource, m.id]);
  return (
    <div
      lang={detectLang(view.text)}
      data-testid={`message-${view.role}`}
      className={cn(
        "max-w-[75%] rounded-lg px-3 py-2 text-sm",
        view.role === "user"
          ? "self-end whitespace-pre-wrap bg-neutral-900 text-white dark:bg-neutral-100 dark:text-neutral-900"
          : abstain
            ? "self-start border border-dashed border-amber-400 bg-amber-50 text-amber-950 dark:bg-amber-950/30 dark:text-amber-100"
            : "self-start bg-neutral-100 dark:bg-neutral-800",
      )}
    >
      {view.role === "user" ? (
        view.text
      ) : (
        <>
          {abstain && (
            <p className="mb-1 flex items-center gap-1 text-xs font-semibold">
              <SearchX className="h-3.5 w-3.5" /> Not found in your documents
            </p>
          )}
          {view.text ? (
            <MarkdownText
              text={view.text}
              sources={view.sources}
              activeMarker={activeMarker}
              onOpenSource={open}
            />
          ) : view.status === "streaming" ? (
            <span className="inline-block h-3 w-24 animate-pulse rounded bg-neutral-300 dark:bg-neutral-600" aria-label="Generating" />
          ) : null}
          {view.unsupported.length > 0 && (
            <ul
              data-testid="unsupported"
              className="mt-2 border-t border-amber-300 pt-1 text-xs text-amber-800 dark:text-amber-300"
            >
              {view.unsupported.map((r) => (
                <li key={`${r.start}:${r.end}`} className="flex gap-1">
                  <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />
                  <span
                    data-testid="flagged"
                    title={r.verdict ?? "unsupported"}
                    className="underline decoration-dotted underline-offset-2"
                  >
                    {view.text.slice(r.start, r.end).trim()}
                  </span>
                </li>
              ))}
            </ul>
          )}
          {view.status === "cancelled" && <em className="block text-xs opacity-70">Stopped</em>}
          {view.status === "failed" && (
            <span role="alert" className="mt-1 block text-xs text-red-600">
              {view.error?.message ?? "Generation failed"}
              {view.error?.retryable ? " You can try again." : ""}
            </span>
          )}
          {(onRegenerate || (m.generationCount ?? 0) > 1) && m.status !== "streaming" && (
            <div className="mt-1 flex items-center gap-2 text-xs text-neutral-500">
              {(m.generationCount ?? 0) > 1 && (
                <span className="flex items-center gap-1" data-testid="generation-nav">
                  <button type="button" aria-label="Previous answer" disabled={!shown.canOlder} onClick={shown.older}>
                    <ChevronLeft className="h-3.5 w-3.5" />
                  </button>
                  <span>
                    {shown.position} / {m.generationCount}
                  </span>
                  <button type="button" aria-label="Next answer" disabled={!shown.canNewer} onClick={shown.newer}>
                    <ChevronRight className="h-3.5 w-3.5" />
                  </button>
                </span>
              )}
              {onRegenerate && (
                <button
                  type="button"
                  className="flex items-center gap-1 disabled:opacity-50"
                  disabled={regenerateDisabled}
                  onClick={() => onRegenerate(m.id)}
                >
                  <RefreshCw className="h-3.5 w-3.5" /> Regenerate
                </button>
              )}
            </div>
          )}
          {view.traceId && (
            <Link href={traceHref(view.traceId)} className="mt-1 block text-xs text-neutral-500 underline">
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
  onRegenerate,
  regenerateDisabled = false,
}: {
  messages: ChatMessage[];
  active: ActiveSource | null;
  onOpenSource: (messageId: string, source: Source) => void;
  /** When set, the last assistant message gets a Regenerate button. */
  onRegenerate?: (messageId: string) => void;
  regenerateDisabled?: boolean;
}) {
  const lastAssistant = [...messages].reverse().find((m) => m.role === "assistant");
  const lastId = messages[messages.length - 1]?.id === lastAssistant?.id ? lastAssistant?.id : undefined;
  return (
    <>
      {messages.map((m) => (
        <MessageBubble
          key={m.id}
          m={m}
          activeMarker={active?.messageId === m.id ? active.source.marker : null}
          onOpenSource={onOpenSource}
          onRegenerate={m.id === lastId ? onRegenerate : undefined}
          regenerateDisabled={m.id === lastId ? regenerateDisabled : false}
        />
      ))}
    </>
  );
}
