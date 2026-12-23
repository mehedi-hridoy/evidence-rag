"use client";

import { ArrowUp, Square } from "lucide-react";
import { useEffect, useLayoutEffect, useRef } from "react";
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
}) {
  const box = useRef<HTMLTextAreaElement>(null);

  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, MAX_HEIGHT)}px`;
  }, [value]);

  // Not on phones or touch screens: focusing there opens the keyboard over the page.
  useEffect(() => {
    if (autoFocus && ready && window.matchMedia?.("(min-width: 768px) and (pointer: fine)").matches) box.current?.focus();
  }, [autoFocus, ready]);

  const canSend = ready && !busy && value.trim() !== "";

  return (
    <form
      className="flex flex-wrap items-end gap-2 rounded-3xl border border-line bg-composer p-2.5 shadow-sm focus-within:border-neutral-400 dark:focus-within:border-neutral-500"
      onSubmit={(e) => {
        e.preventDefault();
        if (canSend) onSubmit();
      }}
    >
      <textarea
        ref={box}
        rows={1}
        aria-label="Ask a question"
        placeholder={ready || loading ? "Ask a question..." : "No index to ask yet"}
        value={value}
        lang={detectLang(value)}
        disabled={!ready}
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
          footer ? "basis-full" : "flex-1",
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
