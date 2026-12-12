"use client";

import { useQuery } from "@tanstack/react-query";
import { Square } from "lucide-react";
import { Fragment, useEffect, useRef, useState } from "react";
import { getPassage } from "@/lib/api";
import { splitCitations, type ChatMessage, type Source } from "@/lib/chat-model";
import { useConversation } from "@/lib/use-chat";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

const chipClass =
  "mx-0.5 rounded-full border border-neutral-300 px-1.5 py-0 align-baseline text-xs hover:bg-neutral-200 dark:border-neutral-600 dark:hover:bg-neutral-700";

function PassageCard({ source, onClose }: { source: Source; onClose: () => void }) {
  const { document_id: docId, start_char: start, end_char: end } = source;
  const q = useQuery({
    queryKey: ["passage", docId, start, end],
    queryFn: () => getPassage(docId as string, start as number, end as number),
    enabled: docId !== null && start !== null && end !== null,
  });
  return (
    <div className="mt-2 rounded-md border border-neutral-300 bg-white p-2 text-xs dark:border-neutral-700 dark:bg-neutral-900">
      <div className="mb-1 flex items-center justify-between gap-2">
        <strong className="truncate">
          [{source.marker}] {q.data?.filename ?? source.filename ?? "Source"}
          {source.heading_path?.length ? ` > ${source.heading_path.join(" > ")}` : ""}
        </strong>
        <button type="button" className="underline" onClick={onClose}>
          Close
        </button>
      </div>
      {q.isPending && q.fetchStatus !== "idle" && <p className="text-neutral-500">Loading...</p>}
      {q.isError && (
        <p role="alert" className="text-red-600">
          Could not load the passage.
        </p>
      )}
      {q.data && (
        <p className="whitespace-pre-wrap">
          <span className="text-neutral-500">{q.data.before}</span>
          <mark className="bg-yellow-200 text-inherit dark:bg-yellow-700/60">{q.data.text}</mark>
          <span className="text-neutral-500">{q.data.after}</span>
        </p>
      )}
    </div>
  );
}

function CitedText({
  message,
  active,
  onPick,
}: {
  message: ChatMessage;
  active: string | null;
  onPick: (marker: string | null) => void;
}) {
  return (
    <>
      {splitCitations(message.text).map((part, i) => {
        if (part.kind === "text") return <Fragment key={i}>{part.text}</Fragment>;
        return (
          <Fragment key={i}>
            {part.markers.map((marker) => {
              const src = message.sources[marker];
              const resolvable = !!src && src.document_id !== null && src.start_char !== null;
              return (
                <button
                  key={marker}
                  type="button"
                  disabled={!resolvable}
                  aria-pressed={active === marker}
                  title={resolvable ? (src.filename ?? "Show source") : "Source not available"}
                  className={cn(chipClass, !resolvable && "opacity-50", active === marker && "bg-neutral-200 dark:bg-neutral-700")}
                  onClick={() => onPick(active === marker ? null : marker)}
                >
                  {marker}
                </button>
              );
            })}
          </Fragment>
        );
      })}
    </>
  );
}

function MessageBubble({ m }: { m: ChatMessage }) {
  const [active, setActive] = useState<string | null>(null);
  const activeSource = active ? m.sources[active] : undefined;
  return (
    <div
      data-testid={`message-${m.role}`}
      className={cn(
        "max-w-[75%] rounded-lg px-3 py-2 text-sm whitespace-pre-wrap",
        m.role === "user"
          ? "self-end bg-neutral-900 text-white dark:bg-neutral-100 dark:text-neutral-900"
          : "self-start bg-neutral-100 dark:bg-neutral-800",
      )}
    >
      {m.role === "user" ? (
        m.text
      ) : (
        <>
          {m.text ? (
            <CitedText message={m} active={active} onPick={setActive} />
          ) : m.status === "streaming" ? (
            "..."
          ) : null}
          {m.status === "cancelled" && <em className="block text-xs opacity-70">Stopped</em>}
          {m.status === "failed" && (
            <span role="alert" className="mt-1 block text-xs text-red-600">
              {m.error?.message ?? "Generation failed"}
              {m.error?.retryable ? " You can try again." : ""}
            </span>
          )}
          {activeSource && <PassageCard source={activeSource} onClose={() => setActive(null)} />}
        </>
      )}
    </div>
  );
}

export function ChatPanel({
  collectionId,
  conversationId,
  indexed,
  onCreated,
}: {
  collectionId: string | null;
  conversationId: string | null;
  indexed: boolean;
  onCreated: (id: string) => void;
}) {
  if (!collectionId) {
    return (
      <div className="flex flex-1 items-center justify-center text-sm text-neutral-500">
        Select or create a collection to start.
      </div>
    );
  }
  return <Conversation
      collectionId={collectionId}
      conversationId={conversationId}
      indexed={indexed}
      onCreated={onCreated}
    />;
}

function Conversation({
  collectionId,
  conversationId,
  indexed,
  onCreated,
}: {
  collectionId: string;
  conversationId: string | null;
  indexed: boolean;
  // The panel is remounted on conversation switch; the id is only read at mount.
  onCreated: (id: string) => void;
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

  return (
    <section className="flex min-w-0 flex-1 flex-col">
      <div className="flex flex-1 flex-col gap-3 overflow-y-auto p-4" aria-live="polite">
        {chat.hasOlder && (
          <Button variant="outline" size="sm" className="self-center" onClick={() => void chat.loadOlder()}>
            Load earlier messages
          </Button>
        )}
        {chat.loading && <p className="m-auto text-sm text-neutral-500">Loading conversation...</p>}
        {!chat.loading && chat.messages.length === 0 && (
          <p className="m-auto text-sm text-neutral-500">Ask a question about this collection.</p>
        )}
        {chat.messages.map((m) => (
          <MessageBubble key={m.id} m={m} />
        ))}
        <div ref={bottom} />
      </div>

      {chat.error && (
        <p role="alert" className="mx-4 rounded-md bg-red-100 px-3 py-2 text-sm text-red-900">
          {chat.error}
        </p>
      )}

      <form
        className="flex gap-2 p-4"
        onSubmit={(e) => {
          e.preventDefault();
          const t = text;
          void chat.send(t).then((ok) => {
            if (ok) setText("");
          });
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
