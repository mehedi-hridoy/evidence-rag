"use client";

import { ArrowDown } from "lucide-react";
import { useLayoutEffect, useRef, useState } from "react";
import { useConversation } from "@/lib/use-chat";
import { Composer } from "@/components/composer";
import { Thread, type ActiveSource } from "@/components/message-bubble";
import type { Source } from "@/lib/chat-model";

/** Within this many pixels of the end the reader counts as "at the bottom". */
const BOTTOM_SLACK = 80;

function ThreadSkeleton() {
  return (
    <div role="status" aria-label="Loading conversation" className="flex flex-col gap-4">
      <div className="h-10 w-1/3 animate-pulse self-end rounded-3xl bg-hover" />
      <div className="h-20 w-full animate-pulse rounded-lg bg-hover" />
      <div className="h-10 w-1/4 animate-pulse self-end rounded-3xl bg-hover" />
    </div>
  );
}

export interface ChatPanelProps {
  /** Empty until a new chat has a collection. */
  collectionId: string;
  conversationId: string | null;
  indexed: boolean;
  /** Collections are still loading, so `indexed` is not known yet. */
  loading?: boolean;
  active: ActiveSource | null;
  onCreated: (id: string) => void;
  onOpenSource: (messageId: string, source: Source) => void;
  /** Remounts the thread (used by the retry button after a failed load). */
  onReload: () => void;
  /** Collection picker, for a chat that does not exist yet. */
  picker?: React.ReactNode;
  /** Why the composer cannot be used, if it cannot. */
  notice?: React.ReactNode;
}

export function ChatPanel({
  collectionId,
  conversationId,
  indexed,
  loading = false,
  active,
  onCreated,
  onOpenSource,
  onReload,
  picker,
  notice,
}: ChatPanelProps) {
  const chat = useConversation({
    collectionId,
    initialConversationId: conversationId,
    onCreated,
  });
  const [text, setText] = useState("");
  const scroller = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  const [atBottom, setAtBottom] = useState(true);
  const empty = chat.messages.length === 0 && !chat.loading && !(chat.error && conversationId);

  // Follow the answer only while the reader is at the end.
  useLayoutEffect(() => {
    const el = scroller.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
  }, [chat.messages, chat.loading]);

  const toBottom = () => {
    stick.current = true;
    setAtBottom(true);
    const el = scroller.current;
    if (el) el.scrollTop = el.scrollHeight;
  };

  const submit = () => {
    const sent = text;
    toBottom();
    void chat.send(sent).then((ok) => {
      if (ok) setText((now) => (now === sent ? "" : now));
    });
  };

  return (
    <section className="relative flex min-w-0 flex-1 flex-col">
      {empty ? (
        <div className="flex flex-[2] flex-col justify-end px-4 pb-6">
          <h2 className="text-center text-2xl font-medium sm:text-3xl">
            What would you like to know?
          </h2>
        </div>
      ) : (
        <div
          ref={scroller}
          data-testid="thread-scroll"
          className="min-h-0 flex-1 overflow-y-auto"
          onScroll={(e) => {
            const el = e.currentTarget;
            const near = el.scrollHeight - el.scrollTop - el.clientHeight <= BOTTOM_SLACK;
            stick.current = near;
            setAtBottom(near);
          }}
        >
          <div className="mx-auto flex w-full max-w-3xl flex-col gap-6 px-4 py-6" aria-live="polite">
            {chat.hasOlder && (
              <button
                type="button"
                className="self-center rounded-full border border-line px-3 py-1.5 text-sm text-muted hover:bg-hover"
                onClick={() => {
                  stick.current = false;
                  void chat.loadOlder();
                }}
              >
                Load earlier messages
              </button>
            )}
            {chat.loading && <ThreadSkeleton />}
            <Thread
              messages={chat.messages}
              active={active}
              onOpenSource={onOpenSource}
              onRegenerate={(id) => void chat.regenerate(id)}
              regenerateDisabled={chat.busy}
            />
          </div>
        </div>
      )}

      <div className="relative mx-auto w-full max-w-3xl px-4 pb-3">
        {!empty && !atBottom && (
          <button
            type="button"
            aria-label="Jump to latest"
            title="Jump to latest"
            className="absolute -top-12 left-1/2 flex h-9 w-9 -translate-x-1/2 items-center justify-center rounded-full border border-line bg-popover shadow-md"
            onClick={toBottom}
          >
            <ArrowDown className="h-4 w-4" />
          </button>
        )}
        {chat.error && (
          <div
            role="alert"
            className="mb-2 flex items-center justify-between gap-2 rounded-2xl bg-red-50 px-4 py-2 text-sm text-red-800 dark:bg-red-950/40 dark:text-red-300"
          >
            <span>{chat.error}</span>
            <button
              type="button"
              className="shrink-0 underline"
              onClick={() => (chat.errorKind === "send" && text.trim() ? submit() : onReload())}
            >
              Retry
            </button>
          </div>
        )}
        {notice && <div className="mb-2 px-2 text-center text-sm text-muted">{notice}</div>}
        <Composer
          value={text}
          onChange={setText}
          onSubmit={submit}
          onStop={() => void chat.stop()}
          busy={chat.busy}
          stopping={chat.stopping}
          ready={indexed}
          loading={loading}
          autoFocus
          footer={picker}
        />
      </div>
      {empty && <div className="flex-[3]" />}
    </section>
  );
}
