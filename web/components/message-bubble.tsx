"use client";

import Link from "next/link";
import { memo, useCallback, useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  Check,
  ChevronLeft,
  ChevronRight,
  Copy,
  RefreshCw,
  SearchX,
} from "lucide-react";
import { listGenerations } from "@/lib/api";
import { fromApiMessage, isAbstain, splitCitations, type ChatMessage, type Source } from "@/lib/chat-model";
import { citingSentences } from "@/lib/evidence";
import { langAttr } from "@/lib/lang";
import { SUMMARISE } from "@/components/chat-guide";
import { ClosestPassages } from "@/components/closest-passages";
import { useDemo } from "@/components/demo-gate";
import { traceHref } from "@/lib/routes";
import { cn } from "@/lib/utils";
import { MarkdownText } from "@/components/markdown-text";
import { SourceList } from "@/components/source-list";
import { HowFound } from "@/components/how-found";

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

const action =
  "flex h-8 w-8 items-center justify-center rounded-lg hover:bg-hover disabled:opacity-40 focus-visible:outline-2 focus-visible:outline-neutral-500";

/**
 * Shown until the first token. A local model can take a minute, so it moves and counts instead of
 * looking frozen. `passages` comes from `retrieval.completed`; the counter is hidden from screen
 * readers so it is not announced every second.
 */
function Waiting({ passages }: { passages: number }) {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const id = setInterval(() => setSeconds((n) => n + 1), 1000);
    return () => clearInterval(id);
  }, []);
  return (
    <div role="status" className="text-muted">
      <p className="flex items-center gap-2">
        <span aria-hidden="true" className="h-3 w-3 animate-pulse rounded-full bg-current motion-reduce:animate-none" />
        <span className="animate-pulse motion-reduce:animate-none">
          {passages > 0
            ? `Reading ${passages} ${passages === 1 ? "passage" : "passages"}...`
            : "Searching your documents..."}
        </span>
        {seconds >= 5 && (
          <span aria-hidden="true" data-testid="elapsed" className="text-sm tabular-nums">
            {seconds}s
          </span>
        )}
      </p>
      {seconds >= 15 && (
        <p className="mt-1 text-sm">Local models can take a minute or more. Still working.</p>
      )}
    </div>
  );
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const id = setTimeout(() => setCopied(false), 2000);
    return () => clearTimeout(id);
  }, [copied]);
  const label = copied ? "Copied" : "Copy";
  return (
    <button
      type="button"
      className={action}
      aria-label={label}
      title={label}
      // No clipboard on plain http (other than localhost): the button then stays "Copy".
      onClick={() =>
        void navigator.clipboard?.writeText(text).then(
          () => setCopied(true),
          () => {},
        )
      }
    >
      {copied ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}
    </button>
  );
}

const chip =
  "rounded-full border border-line px-3 py-1.5 text-sm hover:bg-hover disabled:opacity-40 focus-visible:outline-2 focus-visible:outline-neutral-500";

/** Memoized: finished messages keep their object identity, so only the streaming one re-renders. */
export const MessageBubble = memo(function MessageBubble({
  m,
  activeMarker,
  onOpenSource,
  onRegenerate,
  regenerateDisabled = false,
  latest = false,
  onAsk,
}: {
  m: ChatMessage;
  activeMarker: string | null;
  onOpenSource: (messageId: string, source: Source) => void;
  /** Set only on the last assistant message. */
  onRegenerate?: (messageId: string) => void;
  regenerateDisabled?: boolean;
  /** The newest answer keeps its actions on screen; older ones show them on hover or focus. */
  latest?: boolean;
  /** Sends a suggested question. Set only on the last answer. */
  onAsk?: (question: string) => void;
}) {
  const demo = useDemo();
  const shown = useOlderGeneration(m);
  const [steps, setSteps] = useState(false);
  const view = shown.view;
  const abstain = isAbstain(view) && view.status !== "streaming";
  const open = useCallback(
    (src: Source) => onOpenSource(m.id, { ...src, claims: citingSentences(view.text, src.marker) }),
    [onOpenSource, m.id, view.text],
  );

  if (view.role === "user") {
    return (
      <div
        lang={langAttr(view)}
        data-testid="message-user"
        className="max-w-[80%] self-end rounded-3xl bg-bubble px-5 py-2.5 text-base leading-7 break-words whitespace-pre-wrap"
      >
        {view.text}
      </div>
    );
  }

  const hasNav = (m.generationCount ?? 0) > 1;
  const showActions =
    m.status !== "streaming" && !!(view.text || onRegenerate || hasNav || (view.traceId && !demo));
  return (
    <div
      lang={langAttr(view)}
      data-testid="message-assistant"
      className="group w-full min-w-0 text-base leading-7 break-words"
    >
      {abstain && (
        <p className="mb-1 flex items-center gap-1.5 text-sm text-muted">
          <SearchX className="h-4 w-4" /> Not found in your documents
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
        <Waiting passages={Object.keys(view.sources).length} />
      ) : null}
      {view.status !== "streaming" && <SourceList text={view.text} sources={view.sources} onOpen={open} />}
      {abstain && (
        <div className="mt-3 text-sm">
          <p className="text-muted">
            It may be written in other words. Name the thing you are looking for, or look for yourself:
          </p>
          <div className="mt-2 flex flex-wrap items-start gap-2">
            {view.traceId && <ClosestPassages traceId={view.traceId} onOpen={open} />}
            {onAsk && (
              <button type="button" className={chip} disabled={regenerateDisabled} onClick={() => onAsk(SUMMARISE)}>
                Summarise the document
              </button>
            )}
          </div>
        </div>
      )}
      {view.finishReason === "general" && (
        <div className="mt-2 text-sm text-muted">
          <p>General answer, not from your documents. It can be wrong or out of date.</p>
          {onRegenerate && view.status !== "streaming" && (
            <button type="button" className={cn(chip, "mt-2")} disabled={regenerateDisabled} onClick={() => onRegenerate(m.id)}>
              Search my documents instead
            </button>
          )}
        </div>
      )}
      {view.finishReason === "overview_partial" && (
        <p className="mt-2 text-sm text-muted">
          This overview read passages spread from start to end, not every page.
        </p>
      )}
      {view.finishReason === "length" && (
        <p className="mt-2 text-sm text-muted">This answer reached its length limit and stops early.</p>
      )}
      {view.unsupported.length > 0 && (
        <details data-testid="unsupported" className="mt-2 text-sm text-muted">
          <summary className="flex w-fit cursor-pointer items-center gap-1.5">
            <AlertTriangle className="h-4 w-4 text-amber-600 dark:text-amber-400" />
            {view.unsupported.length === 1
              ? "1 statement could not be confirmed in the sources"
              : `${view.unsupported.length} statements could not be confirmed in the sources`}
          </summary>
          <ul className="mt-1 space-y-1 border-l-2 border-amber-400/60 pl-3">
            {view.unsupported.map((r) => (
              <li key={`${r.start}:${r.end}`}>
                <span
                  data-testid="flagged"
                  title={r.verdict ?? "unsupported"}
                  className="underline decoration-dotted underline-offset-4"
                >
                  {view.text.slice(r.start, r.end).trim()}
                </span>
              </li>
            ))}
          </ul>
          {view.traceId && (
            <div className="mt-2">
              <ClosestPassages traceId={view.traceId} onOpen={open} />
            </div>
          )}
        </details>
      )}
      {view.status === "cancelled" && <em className="block text-sm text-muted">Stopped</em>}
      {view.status === "failed" && (
        <span role="alert" className="mt-1 block text-sm text-red-700 dark:text-red-400">
          {view.error?.message ?? "Generation failed"}
          {view.error?.retryable ? " You can try again." : ""}
        </span>
      )}
      {showActions && (
        <div
          className={cn(
            "mt-1 -ml-2 flex items-center gap-0.5 text-muted",
            !latest &&
              "focus-within:opacity-100 group-hover:opacity-100 [@media(hover:hover)]:opacity-0",
          )}
        >
          {view.text && <CopyButton text={view.text} />}
          {onRegenerate && view.finishReason !== "small_talk" && (
            <button
              type="button"
              className={action}
              aria-label="Regenerate"
              title="Regenerate"
              disabled={regenerateDisabled}
              onClick={() => onRegenerate(m.id)}
            >
              <RefreshCw className="h-4 w-4" />
            </button>
          )}
          {hasNav && (
            <span className="flex items-center text-sm" data-testid="generation-nav">
              <button
                type="button"
                className={action}
                aria-label="Previous answer"
                title="Previous answer"
                disabled={!shown.canOlder}
                onClick={shown.older}
              >
                <ChevronLeft className="h-4 w-4" />
              </button>
              <span className="tabular-nums">
                {shown.position} / {m.generationCount}
              </span>
              <button
                type="button"
                className={action}
                aria-label="Next answer"
                title="Next answer"
                disabled={!shown.canNewer}
                onClick={shown.newer}
              >
                <ChevronRight className="h-4 w-4" />
              </button>
            </span>
          )}
          {view.traceId && view.finishReason !== "small_talk" && view.finishReason !== "general" && (
            <button
              type="button"
              aria-expanded={steps}
              className="h-8 rounded-lg px-2 text-sm hover:bg-hover focus-visible:outline-2 focus-visible:outline-neutral-500"
              onClick={() => setSteps(!steps)}
            >
              How this was found
            </button>
          )}
          {view.traceId && !demo && (
            <Link href={traceHref(view.traceId)} className={action} aria-label="Trace" title="Trace">
              <Activity className="h-4 w-4" />
            </Link>
          )}
        </div>
      )}
      {steps && view.traceId && view.status !== "streaming" && (
        <HowFound
          traceId={view.traceId}
          cited={new Set(splitCitations(view.text).flatMap((p) => (p.kind === "cite" ? p.markers : [])))}
          flagged={view.unsupported.length}
          onOpen={open}
        />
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
  onAsk,
}: {
  messages: ChatMessage[];
  active: ActiveSource | null;
  onOpenSource: (messageId: string, source: Source) => void;
  /** When set, the last assistant message gets a Regenerate button. */
  onRegenerate?: (messageId: string) => void;
  regenerateDisabled?: boolean;
  onAsk?: (question: string) => void;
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
          latest={m.id === lastId}
          onAsk={m.id === lastId ? onAsk : undefined}
        />
      ))}
    </>
  );
}
