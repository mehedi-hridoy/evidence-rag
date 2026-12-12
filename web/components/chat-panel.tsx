"use client";

import { Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useConversation } from "@/lib/use-chat";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Thread, type ActiveSource } from "@/components/message-bubble";
import type { Source } from "@/lib/chat-model";

function ThreadSkeleton() {
  return (
    <div role="status" aria-label="Loading conversation" className="flex flex-col gap-3">
      <div className="h-8 w-1/3 animate-pulse self-end rounded-lg bg-neutral-200 dark:bg-neutral-800" />
      <div className="h-16 w-2/3 animate-pulse rounded-lg bg-neutral-200 dark:bg-neutral-800" />
      <div className="h-8 w-1/4 animate-pulse self-end rounded-lg bg-neutral-200 dark:bg-neutral-800" />
    </div>
  );
}

export function ChatPanel({
  collectionId,
  conversationId,
  indexed,
  active,
  onCreated,
  onOpenSource,
  onReload,
}: {
  collectionId: string | null;
  conversationId: string | null;
  indexed: boolean;
  active: ActiveSource | null;
  onCreated: (id: string) => void;
  onOpenSource: (messageId: string, source: Source) => void;
  /** Remounts the thread (used by the retry button after a failed load). */
  onReload: () => void;
}) {
  if (!collectionId) {
    return (
      <div className="flex flex-1 items-center justify-center text-sm text-neutral-500">
        Select a collection to start a chat.
      </div>
    );
  }
  return (
    <Conversation
      collectionId={collectionId}
      conversationId={conversationId}
      indexed={indexed}
      active={active}
      onCreated={onCreated}
      onOpenSource={onOpenSource}
      onReload={onReload}
    />
  );
}

function Conversation({
  collectionId,
  conversationId,
  indexed,
  active,
  onCreated,
  onOpenSource,
  onReload,
}: {
  collectionId: string;
  conversationId: string | null;
  indexed: boolean;
  active: ActiveSource | null;
  onCreated: (id: string) => void;
  onOpenSource: (messageId: string, source: Source) => void;
  onReload: () => void;
}) {
  const chat = useConversation({
    collectionId,
    initialConversationId: conversationId,
    onCreated,
  });
  const [text, setText] = useState("");
  const bottom = useRef<HTMLDivElement>(null);
  const last = chat.messages[chat.messages.length - 1];
  const scrollKey = `${chat.messages.length}:${last?.text.length ?? 0}`;
  useEffect(() => {
    bottom.current?.scrollIntoView?.({ block: "end" });
  }, [scrollKey]);

  const submit = () => {
    const t = text;
    void chat.send(t).then((ok) => {
      if (ok) setText("");
    });
  };

  return (
    <section className="flex min-w-0 flex-1 flex-col">
      <div className="flex flex-1 flex-col gap-3 overflow-y-auto p-4" aria-live="polite">
        {chat.hasOlder && (
          <Button variant="outline" size="sm" className="self-center" onClick={() => void chat.loadOlder()}>
            Load earlier messages
          </Button>
        )}
        {chat.loading && <ThreadSkeleton />}
        {!chat.loading && chat.messages.length === 0 && (
          <p className="m-auto text-sm text-neutral-500">
            {indexed
              ? "Ask a question about this collection."
              : "This collection has no index yet. Upload documents and build the index on the Collections page."}
          </p>
        )}
        <Thread
          messages={chat.messages}
          active={active}
          onOpenSource={onOpenSource}
          onRegenerate={(id) => void chat.regenerate(id)}
          regenerateDisabled={chat.busy}
        />
        <div ref={bottom} />
      </div>

      {chat.error && (
        <div
          role="alert"
          className="mx-4 flex items-center justify-between gap-2 rounded-md bg-red-100 px-3 py-2 text-sm text-red-900"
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

      <form
        className="flex gap-2 p-4"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <Input
          placeholder={indexed ? "Ask a question..." : "Build the index first"}
          value={text}
          onChange={(e) => setText(e.target.value)}
          disabled={chat.busy || !indexed}
        />
        {chat.busy ? (
          <Button type="button" variant="destructive" disabled={chat.stopping} onClick={() => void chat.stop()}>
            <Square className="h-3.5 w-3.5" /> {chat.stopping ? "Stopping..." : "Stop"}
          </Button>
        ) : (
          <Button type="submit" disabled={!text.trim() || !indexed}>
            Send
          </Button>
        )}
      </form>
    </section>
  );
}
