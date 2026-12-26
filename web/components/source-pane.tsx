"use client";

import { useQuery } from "@tanstack/react-query";
import { X } from "lucide-react";
import { Fragment, useEffect, useMemo, useRef } from "react";
import { getPassage } from "@/lib/api";
import type { Source } from "@/lib/chat-model";
import { evidenceSpans } from "@/lib/evidence";
import { detectLang } from "@/lib/lang";
import { useSourceWidth } from "@/lib/panels";
import { reflow } from "@/lib/reflow";
import { ResizeHandle } from "@/components/resize-handle";

/**
 * The whole cited passage, tinted, with the sentences closest to the answer marked more strongly, or
 * all of it if none stand out. The match is a guess, so the line above the text says what is what.
 */
function Passage({ text, before, after, claims }: { text: string; before: string; after: string; claims: string[] }) {
  const first = useRef<HTMLElement>(null);
  const spans = useMemo(() => evidenceSpans(text, claims), [text, claims]);
  useEffect(() => {
    first.current?.scrollIntoView?.({ block: "center" });
  }, [spans]);
  const shown = spans.length ? spans : [{ start: 0, end: text.length }];
  return (
    <>
      <p className="text-xs text-muted">
        {spans.length
          ? "The tinted passage is the cited source. The stronger highlight is the closest match to the answer, found by comparing words, so check the rest too."
          : "The highlighted passage is the cited source."}
      </p>
      <p lang={detectLang(text)} className="break-words whitespace-pre-wrap leading-7">
        <span className="text-muted">{before}</span>
        <span data-testid="cited-passage" className="bg-evidence/35 box-decoration-clone">
          {shown.map((s, i) => (
            <Fragment key={s.start}>
              {text.slice(i ? shown[i - 1].end : 0, s.start)}
              <mark
                ref={i === 0 && spans.length ? first : undefined}
                className="rounded-sm bg-evidence box-decoration-clone px-0.5 text-inherit"
              >
                {text.slice(s.start, s.end)}
              </mark>
              {i === shown.length - 1 && text.slice(s.end)}
            </Fragment>
          ))}
        </span>
        <span className="text-muted">{after}</span>
      </p>
    </>
  );
}

const NO_CLAIMS: string[] = [];

/** Right-hand pane showing the cited span between its surrounding context. Escape closes it. */
export function SourcePane({ source, onClose }: { source: Source; onClose: () => void }) {
  const { document_id: docId, start_char: start, end_char: end } = source;
  const q = useQuery({
    queryKey: ["passage", docId, start, end],
    queryFn: () => getPassage(docId as string, start as number, end as number),
    enabled: docId !== null && start !== null && end !== null,
  });
  const path = source.location ?? (source.heading_path?.length ? source.heading_path.join(" > ") : null);
  // One piece while joining lines: the cuts fall in the middle of them.
  const passage = useMemo(() => {
    if (!q.data) return null;
    const { before, text, after, filename } = q.data;
    const whole = before + text + after;
    const shown = /\.pdf$/i.test(filename) ? reflow(whole) : whole;
    const from = before.length;
    const to = from + text.length;
    return { before: shown.slice(0, from), text: shown.slice(from, to), after: shown.slice(to) };
  }, [q.data]);
  const pane = useRef<HTMLElement>(null);
  const width = useSourceWidth();
  const close = useRef<HTMLButtonElement>(null);
  const opener = useRef<HTMLElement | null>(null);

  // Below lg the panel covers the page, so what is behind it leaves the tab order. Declared first:
  // its cleanup must run before focus goes back to the citation.
  useEffect(() => {
    const narrow = window.matchMedia?.("(max-width: 1023px)");
    if (!narrow) return;
    let hidden: HTMLElement[] = [];
    const restore = () => {
      for (const el of hidden) el.inert = false;
      hidden = [];
    };
    const apply = () => {
      restore();
      if (!narrow.matches) return;
      // Stops at the app shell, so dialogs outside it (the access-key prompt) stay usable.
      let node: HTMLElement | null = pane.current;
      while (node && !node.hasAttribute("data-shell")) {
        for (const el of node.parentElement?.children ?? []) {
          if (el !== node && el instanceof HTMLElement && !el.inert) {
            el.inert = true;
            hidden.push(el);
          }
        }
        node = node.parentElement;
      }
    };
    apply();
    narrow.addEventListener("change", apply);
    return () => {
      narrow.removeEventListener("change", apply);
      restore();
    };
  }, []);

  // The citation last used to open or switch the panel gets focus back when it closes.
  useEffect(() => {
    const el = document.activeElement;
    if (el instanceof HTMLElement && el !== document.body && !pane.current?.contains(el)) {
      opener.current = el;
    }
  }, [source]);

  useEffect(() => {
    close.current?.focus();
    return () => opener.current?.focus();
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && !e.isComposing && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <>
      <ResizeHandle
        panel={width}
        side="right"
        label="Resize source panel"
        controls="source-pane"
        className="max-lg:hidden"
      />
      <aside
        id="source-pane"
        style={{ "--panel": `${width.width}px` } as React.CSSProperties}
        ref={pane}
        aria-label="Source"
        className="source-pane flex shrink-0 lg:w-(--panel) flex-col gap-3 overflow-y-auto bg-sidebar p-4 text-sm max-lg:fixed max-lg:inset-y-0 max-lg:right-0 max-lg:z-20 max-lg:w-full max-lg:max-w-md max-lg:shadow-2xl"
      >
        <div className="sticky -top-4 z-10 -mx-4 -mt-4 flex items-start justify-between gap-2 bg-sidebar px-4 pt-4 pb-2">
          <div className="min-w-0">
            <h2 className="break-words font-semibold">
              [{source.marker}] {q.data?.filename ?? source.filename ?? "Source"}
            </h2>
            {path && <p className="text-xs text-muted">{path}</p>}
          </div>
          <button
            ref={close}
            type="button"
            aria-label="Close source"
            title="Close source"
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-muted hover:bg-hover focus-visible:outline-2 focus-visible:outline-neutral-500"
            onClick={onClose}
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        {q.isPending && q.fetchStatus !== "idle" && (
          <div role="status" aria-label="Loading passage" className="flex flex-col gap-2">
            <div className="h-3 animate-pulse rounded bg-hover" />
            <div className="h-3 w-5/6 animate-pulse rounded bg-hover" />
            <div className="h-3 w-2/3 animate-pulse rounded bg-hover" />
          </div>
        )}
        {q.isError && (
          <div role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-xs text-red-800 dark:bg-red-950/40 dark:text-red-300">
            {q.error instanceof Error ? q.error.message : "Could not load the passage."}{" "}
            <button type="button" className="underline" onClick={() => void q.refetch()}>
              Retry
            </button>
          </div>
        )}
        {passage && (
          <Passage
            text={passage.text}
            before={passage.before}
            after={passage.after}
            claims={source.claims ?? NO_CLAIMS}
          />
        )}
      </aside>
    </>
  );
}
