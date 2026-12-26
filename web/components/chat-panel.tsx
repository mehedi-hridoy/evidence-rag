"use client";

import { ArrowDown } from "lucide-react";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { Collection } from "@/lib/api";
import type { AttachStep } from "@/lib/attach-flow";
import { ACCEPT, collectionName, isSupported } from "@/lib/files";
import { mayTakeFocus } from "@/lib/focus";
import { useAttachments } from "@/lib/use-attachments";
import { useConversation } from "@/lib/use-chat";
import { AttachmentChips } from "@/components/attachment-chips";
import { ChatGuide, SAMPLE_STARTERS, STARTERS } from "@/components/chat-guide";
import { CollectionPicker } from "@/components/collection-picker";
import { Composer } from "@/components/composer";
import { useDemo } from "@/components/demo-gate";
import { DemoUploadNote } from "@/components/demo-upload-note";
import { Thread, type ActiveSource } from "@/components/message-bubble";
import type { Source } from "@/lib/chat-model";
import { detectLang } from "@/lib/lang";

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

const STEP_TEXT: Record<AttachStep, string> = {
  preparing: "Finishing the previous step...",
  creating: "Creating the collection...",
  uploading: "Uploading the files...",
  indexing: "Indexing. This can take a few minutes for large files...",
  waiting: "Waiting for another index build to finish...",
  asking: "Asking your question...",
};

/** The collection choice of a chat that does not exist yet. */
export interface NewChatTarget {
  collections: Collection[];
  /** What a question without files would go to. */
  selectedId: string | null;
  /** The reader chose it (picker, or "Ask" on the Documents page), so files go there too. */
  chosen: boolean;
  onSelect: (id: string) => void;
}

export interface ChatPanelProps {
  /** Empty until a new chat has a collection. */
  collectionId: string;
  conversationId: string | null;
  indexed: boolean;
  /** Collections are still loading, so `indexed` is not known yet. */
  loading?: boolean;
  active: ActiveSource | null;
  onCreated: (id: string, collectionId?: string) => void;
  onOpenSource: (messageId: string, source: Source) => void;
  /** Remounts the thread (used by the retry button after a failed load). */
  onReload: () => void;
  newChat?: NewChatTarget;
  /** Name of an existing chat's collection. */
  collectionName?: string;
  /** An existing chat is about a sample: added files cannot go there. */
  sample?: boolean;
  /** Files added from such a chat, with no question, are ready in this collection. */
  onOwnCollection?: (id: string) => void;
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
  newChat,
  collectionName: chatCollection,
  sample = false,
  onOwnCollection,
  notice,
}: ChatPanelProps) {
  const chat = useConversation({
    collectionId,
    initialConversationId: conversationId,
    onCreated,
  });
  const demo = useDemo();
  const [text, setText] = useState("");
  const scroller = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  const [atBottom, setAtBottom] = useState(true);
  const attach = useAttachments();
  // What the picker was set to while files were attached: undefined = not touched, null = new.
  const [choice, setChoice] = useState<string | null | undefined>(undefined);
  const [dragging, setDragging] = useState(false);
  const [focusAsk, setFocusAsk] = useState(0);
  const section = useRef<HTMLElement>(null);
  const attached = attach.files.length > 0;
  const sending = attach.step !== null;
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

  // Where attached files will go. Null: a new collection named after the first one.
  const picked = !newChat
    ? (attach.createdId ?? (sample ? null : collectionId))
    : (attach.createdId ??
      (choice !== undefined ? choice : newChat.chosen ? newChat.selectedId : null));
  // Nothing can be added to a sample, so those files start a collection of the reader's own.
  const target = newChat?.collections.some((c) => c.id === picked && c.sample) ? null : picked;
  const newName = attached
    ? collectionName(
        attach.files[0].name,
        // Not counting the one this job just made, or its name would gain a "(2)".
        (newChat?.collections ?? []).filter((c) => c.id !== attach.createdId).map((c) => c.name),
      )
    : null;
  const targetName = newChat
    ? newChat.collections.find((c) => c.id === target)?.name
    : chatCollection;

  const starters =
    !attached && newChat?.collections.find((c) => c.id === collectionId)?.sample
      ? SAMPLE_STARTERS
      : STARTERS;

  const busy = chat.busy || sending;
  // After a chip is removed, focus moves to the one that took its place, else to the question.
  const [removedAt, setRemovedAt] = useState<{ index: number } | null>(null);
  useEffect(() => {
    if (!removedAt) return;
    const root = section.current;
    const chips = root?.querySelectorAll<HTMLElement>('[aria-label="Attached files"] button');
    const next =
      chips?.[Math.min(removedAt.index, chips.length - 1)] ??
      root?.querySelector<HTMLElement>("textarea:not(:disabled)") ??
      root?.querySelector<HTMLElement>('[aria-label="Attach files"]');
    next?.focus();
  }, [removedAt]);

  const addFiles = (files: File[]) => {
    if (!busy) attach.add(files);
  };

  // Paste anywhere on the chat; a drop that misses it must not open the file and lose the thread.
  const paste = useRef(addFiles);
  useEffect(() => {
    paste.current = addFiles;
  });
  useEffect(() => {
    const onPaste = (e: ClipboardEvent) => {
      const files = Array.from(e.clipboardData?.files ?? []);
      // Text copied from an office app also carries a picture of itself: let the text through.
      const text = e.clipboardData?.getData("text/plain");
      if (files.length === 0 || (text && !files.some((f) => isSupported(f.name)))) return;
      e.preventDefault();
      paste.current(files);
    };
    const keep = (e: DragEvent) => {
      if (e.dataTransfer?.types.includes("Files")) e.preventDefault();
    };
    window.addEventListener("paste", onPaste);
    window.addEventListener("dragover", keep);
    window.addEventListener("drop", keep);
    return () => {
      window.removeEventListener("paste", onPaste);
      window.removeEventListener("dragover", keep);
      window.removeEventListener("drop", keep);
    };
  }, []);

  useEffect(() => {
    if (focusAsk > 0 && mayTakeFocus()) section.current?.querySelector("textarea")?.focus();
  }, [focusAsk]);

  const sendFiles = async (sent: string) => {
    const running = attach.run(target);
    // Sending from now on, before the first step reports itself.
    attach.setStep((s) => s ?? (target ? "uploading" : "creating"));
    const id = await running;
    if (!id) return;
    // A chat stays about one collection: from a sample chat the files start a new chat.
    const moving = !newChat && sample;
    if (!sent.trim()) {
      // No question: the files are ready, the reader writes one now. Never invented.
      attach.clear();
      setChoice(undefined);
      newChat?.onSelect(id);
      if (moving) onOwnCollection?.(id);
      setFocusAsk((n) => n + 1);
      return;
    }
    attach.setStep("asking");
    toBottom();
    const ok = await (moving ? chat.send(sent, id, true) : chat.send(sent, id));
    attach.setStep(null);
    if (!ok) return;
    attach.clear();
    setText((now) => (now === sent ? "" : now));
  };

  const submit = () => ask(text);
  const ask = (sent: string) => {
    if (busy) return;
    if (attached) return void sendFiles(sent);
    attach.dismiss();
    toBottom();
    void chat.send(sent).then((ok) => {
      if (ok) setText((now) => (now === sent ? "" : now));
    });
  };

  return (
    <section
      ref={section}
      className="relative flex min-w-0 flex-1 flex-col"
      onDragOver={(e) => {
        if (!e.dataTransfer.types.includes("Files")) return;
        e.preventDefault();
        if (!busy) setDragging(true);
      }}
      onDragLeave={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragging(false);
      }}
      onDrop={(e) => {
        // Dragged text must still land in the question box.
        if (!e.dataTransfer.types.includes("Files")) return;
        e.preventDefault();
        setDragging(false);
        addFiles(Array.from(e.dataTransfer.files));
      }}
    >
      {dragging && (
        <div className="pointer-events-none absolute inset-2 z-10 flex items-center justify-center rounded-3xl border-2 border-dashed border-neutral-400 bg-background/90 text-base font-medium">
          Drop files to attach
        </div>
      )}
      {empty ? (
        <div className="flex flex-[2] flex-col justify-end px-4 pb-6">
          <h2 className="text-center text-2xl font-medium sm:text-3xl">
            What would you like to know?
          </h2>
          <p className="mt-2 text-center text-base text-muted">
            Add a PDF, Markdown or text file (up to {demo ? "5 MB, about 18 pages" : "50 MB"}) and
            ask about it. Every answer links to the passage it came from.
          </p>
          <div className="mt-4 flex flex-wrap justify-center gap-2">
            {!indexed && !attached && !loading && (
              <label className="cursor-pointer rounded-full bg-foreground px-4 py-2 text-sm font-medium text-background focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-neutral-500">
                Add a document
                <input
                  type="file"
                  multiple
                  accept={ACCEPT}
                  className="sr-only"
                  disabled={busy}
                  onChange={(e) => {
                    addFiles(Array.from(e.target.files ?? []));
                    e.target.value = "";
                  }}
                />
              </label>
            )}
            {(indexed || attached) &&
              starters.map((q) => (
                <button
                  key={q}
                  lang={detectLang(q)}
                  type="button"
                  className="rounded-full border border-line px-4 py-2 text-sm hover:bg-hover disabled:opacity-40 focus-visible:outline-2 focus-visible:outline-neutral-500"
                  disabled={busy}
                  onClick={() => ask(q)}
                >
                  {q}
                </button>
              ))}
          </div>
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
              regenerateDisabled={busy}
              onAsk={ask}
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
        {attach.problems.length > 0 && (
          <ul
            data-testid="attach-problems"
            role="status"
            className="mb-2 max-h-24 overflow-y-auto px-2 text-sm text-amber-700 dark:text-amber-400"
          >
            {attach.problems.map((p, i) => (
              <li key={i} className="break-words">
                {p}
              </li>
            ))}
          </ul>
        )}
        {attach.step && (
          <p role="status" data-testid="attach-status" className="mb-2 flex items-center gap-2 px-2 text-sm text-muted">
            <span aria-hidden="true" className="h-2.5 w-2.5 animate-pulse rounded-full bg-current" />
            {STEP_TEXT[attach.step]}
          </p>
        )}
        {attach.error && (
          <div
            role="alert"
            className="mb-2 flex items-center justify-between gap-2 rounded-2xl bg-red-50 px-4 py-2 text-sm text-red-800 dark:bg-red-950/40 dark:text-red-300"
          >
            <span className="min-w-0 break-words">{attach.error}</span>
            {!attach.errorFinal && (
              <button
                type="button"
                className="shrink-0 underline disabled:opacity-40"
                disabled={busy}
                onClick={submit}
              >
                Retry
              </button>
            )}
          </div>
        )}
        {chat.error && !sending && !attach.error && (
          <div
            role="alert"
            className="mb-2 flex items-center justify-between gap-2 rounded-2xl bg-red-50 px-4 py-2 text-sm text-red-800 dark:bg-red-950/40 dark:text-red-300"
          >
            <span>{chat.error}</span>
            {!chat.errorFinal && (
              <button
                type="button"
                className="shrink-0 underline"
                onClick={() => (chat.errorKind === "send" && (text.trim() || attached) ? submit() : onReload())}
              >
                Retry
              </button>
            )}
          </div>
        )}
        {notice && !attached && <div className="mb-2 px-2 text-center text-sm text-muted">{notice}</div>}
        <Composer
          value={text}
          onChange={setText}
          onSubmit={submit}
          onStop={() => (sending && attach.step !== "asking" ? attach.cancel() : void chat.stop())}
          busy={busy}
          stopping={chat.stopping}
          ready={indexed}
          loading={loading}
          autoFocus
          readOnly={sending}
          onAttach={addFiles}
          chips={
            attached ? (
              <AttachmentChips
                files={attach.files}
                locked={busy}
                added={attach.added}
                onRemove={(file) => {
                  setRemovedAt({ index: attach.files.indexOf(file) });
                  attach.remove(file);
                }}
                target={
                  target === null
                    ? `Files will go into a new collection, ${newName}`
                    : `Files will be added to ${targetName ?? newName}`
                }
              />
            ) : undefined
          }
          footer={
            newChat && (newChat.collections.length > 0 || attached) ? (
              <CollectionPicker
                // Files cannot go into a sample, so samples are not offered for them.
                collections={attached ? newChat.collections.filter((c) => !c.sample) : newChat.collections}
                selectedId={attached ? target : newChat.selectedId}
                newName={newName}
                onSelect={(id) => {
                  if (id === attach.createdId) attach.keep();
                  else attach.discard();
                  if (attached) setChoice(id);
                  if (id !== null) newChat.onSelect(id);
                }}
              />
            ) : undefined
          }
        />
        <DemoUploadNote className="mt-2 px-2 text-center" />
      </div>
      {empty && (
        <div className="flex-[3]">
          <ChatGuide />
        </div>
      )}
    </section>
  );
}
