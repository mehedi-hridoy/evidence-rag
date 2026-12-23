"use client";

import { ArrowUp, Plus, Square } from "lucide-react";
import { useEffect, useLayoutEffect, useRef } from "react";
import { ACCEPT } from "@/lib/files";
import { detectLang } from "@/lib/lang";
import { cn } from "@/lib/utils";

const MAX_HEIGHT = 200;
const round =
  "flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-foreground text-background hover:opacity-85 disabled:opacity-30 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-500";

/** Auto-growing question box. Enter sends, Shift+Enter adds a line, Send turns into Stop. */
export function Composer({
  value,
  onChange,
  onSubmit,
  onStop,
  busy,
  stopping,
  ready,
  loading = false,
  autoFocus,
  footer,
  chips,
  onAttach,
  readOnly = false,
}: {
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  onStop: () => void;
  busy: boolean;
  stopping: boolean;
  /** False while the collection has no usable index. */
  ready: boolean;
  /** Whether there is an index is not known yet. */
  loading?: boolean;
  autoFocus: boolean;
  /** Left side of the bottom row (the collection picker). */
  footer?: React.ReactNode;
  /** Attached files. With any, the message can be sent without a question. */
  chips?: React.ReactNode;
  onAttach?: (files: File[]) => void;
  /** The question being sent along with files stays as it is until it has been asked. */
  readOnly?: boolean;
}) {
  const box = useRef<HTMLTextAreaElement>(null);
  const picker = useRef<HTMLInputElement>(null);

  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, MAX_HEIGHT)}px`;
  }, [value]);

  // Not on phones or touch screens: focusing there opens the keyboard over the page. `ready` can
  // turn true late, so never pull the focus out of a dialog or a field (search, a chat rename).
  useEffect(() => {
    if (!autoFocus || !ready) return;
    if (!window.matchMedia?.("(min-width: 768px) and (pointer: fine)").matches) return;
    if (document.querySelector('[aria-modal="true"]') || document.activeElement?.matches("input")) return;
    box.current?.focus();
  }, [autoFocus, ready]);

  const attached = !!chips;
  const canSend = !busy && (attached || (ready && value.trim() !== ""));
  const writable = ready || attached;

  return (
    <form
      className="flex flex-wrap items-end gap-2 rounded-3xl border border-line bg-composer p-2.5 shadow-sm focus-within:border-neutral-400 dark:focus-within:border-neutral-500"
      onSubmit={(e) => {
        e.preventDefault();
        if (canSend) onSubmit();
      }}
    >
      {chips && <div className="-order-2 basis-full">{chips}</div>}
      {onAttach && (
        <>
          <input
            ref={picker}
            type="file"
            data-testid="attach-input"
            accept={ACCEPT}
            multiple
            hidden
            onChange={(e) => {
              const files = Array.from(e.target.files ?? []);
              e.target.value = "";
              if (files.length) onAttach(files);
            }}
          />
          <button
            type="button"
            aria-label="Attach files"
            title="Attach .md, .txt or .pdf files"
            disabled={busy}
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-muted hover:bg-hover disabled:opacity-40 focus-visible:outline-2 focus-visible:outline-neutral-500"
            onClick={() => picker.current?.click()}
          >
            <Plus className="h-5 w-5" />
          </button>
        </>
      )}
      <textarea
        ref={box}
        rows={1}
        aria-label="Ask a question"
        placeholder={writable || loading ? "Ask a question..." : "No index to ask yet"}
        value={value}
        lang={detectLang(value)}
        disabled={!writable}
        readOnly={readOnly}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key !== "Enter" || e.shiftKey) return;
          // Enter that commits an input-method composition (Bangla and others) must not send.
          // keyCode 229 covers Safari, which ends the composition before this event.
          if (e.nativeEvent.isComposing || e.keyCode === 229) return;
          e.preventDefault();
          if (canSend) onSubmit();
        }}
        className={cn(
          "block min-w-0 resize-none bg-transparent px-2 py-1 text-base leading-7 outline-none placeholder:text-muted disabled:cursor-not-allowed",
          // With a picker the box takes its own row; in a thread it shares one with the button.
          footer ? "-order-1 basis-full" : "flex-1",
        )}
      />
      {/* The collection cannot change while the first question is being sent. */}
      {footer && (
        <fieldset disabled={busy} className="min-w-0 flex-1 disabled:opacity-50">
          {footer}
        </fieldset>
      )}
      {busy ? (
        <button
          type="button"
          className={round}
          disabled={stopping}
          aria-label={stopping ? "Stopping..." : "Stop"}
          title={stopping ? "Stopping..." : "Stop"}
          onClick={onStop}
        >
          <Square className="h-3.5 w-3.5 fill-current" />
        </button>
      ) : (
        <button type="submit" className={round} disabled={!canSend} aria-label="Send" title="Send">
          <ArrowUp className="h-5 w-5" />
        </button>
      )}
    </form>
  );
}
