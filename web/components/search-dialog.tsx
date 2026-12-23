"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useInfiniteQuery } from "@tanstack/react-query";
import { Search, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { searchConversations } from "@/lib/api";
import { detectLang } from "@/lib/lang";
import { chatHref } from "@/lib/routes";
import { cn } from "@/lib/utils";
import { UNTITLED } from "@/components/chat-row";

export const SEARCH_DEBOUNCE_MS = 250;

/** Search chats by title and message text. Full screen on phones. */
export function SearchDialog({
  onClose,
  onNavigate,
}: {
  onClose: () => void;
  /** A result was chosen (closes the dialog and the phone drawer). */
  onNavigate: () => void;
}) {
  const router = useRouter();
  const [text, setText] = useState("");
  const [term, setTerm] = useState("");
  const [index, setIndex] = useState(0);
  const panel = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLUListElement>(null);

  useEffect(() => {
    const id = setTimeout(() => {
      setTerm(text.trim());
      setIndex(0);
    }, SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(id);
  }, [text]);

  // Read while rendering: the input's `autoFocus` runs before any effect.
  const [opener] = useState(() => document.activeElement as HTMLElement | null);
  useEffect(
    () => () => {
      // The ref stays set when React only replays the effect (development strict mode).
      setTimeout(() => !panel.current && opener?.isConnected && opener.focus());
    },
    [opener],
  );

  const q = useInfiniteQuery({
    queryKey: ["conversations", "search", term],
    queryFn: ({ pageParam }) => searchConversations(term, pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
    enabled: term !== "",
  });
  const results = term ? (q.data?.pages.flatMap((p) => p.items) ?? []) : [];
  const active = Math.min(index, results.length - 1);

  useEffect(() => {
    list.current?.querySelector('[aria-selected="true"]')?.scrollIntoView?.({ block: "nearest" });
  }, [active]);

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation(); // not also the phone drawer
      onClose();
    } else if (e.key === "Tab") {
      // Keep the focus inside the dialog.
      const all = [...panel.current!.querySelectorAll<HTMLElement>("input, button, a[tabindex='0']")];
      const edge = e.shiftKey ? all[0] : all[all.length - 1];
      if (document.activeElement === edge) {
        e.preventDefault();
        all[e.shiftKey ? all.length - 1 : 0].focus();
      }
    } else if ((e.target as HTMLElement).tagName === "INPUT" && !e.nativeEvent.isComposing) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        if (results.length) {
          const step = e.key === "ArrowDown" ? 1 : -1;
          setIndex((active + step + results.length) % results.length);
        }
      } else if (e.key === "Enter") {
        e.preventDefault();
        // Within the debounce the list still shows the previous text's results.
        if (text.trim() !== term || !results[active]) return;
        router.push(chatHref(results[active].id));
        onNavigate();
      }
    }
  };

  const status = !term
    ? "Type to search your chats."
    : q.isPending
      ? "Searching..."
      : q.isSuccess && results.length === 0
        ? "No chats found."
        : null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-black/40 md:pt-[12vh]"
      onClick={(e) => e.target === e.currentTarget && onClose()}
    >
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-label="Search chats"
        onKeyDown={onKeyDown}
        className="flex h-full w-full flex-col bg-popover md:h-auto md:max-h-[70vh] md:max-w-xl md:rounded-2xl md:border md:border-line md:shadow-xl"
      >
        <div className="flex items-center gap-2 border-b border-line px-3 py-2">
          <Search aria-hidden="true" className="h-4 w-4 shrink-0 text-muted" />
          <input
            autoFocus
            role="combobox"
            aria-label="Search chats"
            aria-expanded={results.length > 0}
            aria-controls="chat-search-results"
            aria-activedescendant={results[active] ? `chat-result-${results[active].id}` : undefined}
            placeholder="Search chats..."
            maxLength={200}
            lang={detectLang(text)}
            value={text}
            onChange={(e) => setText(e.target.value)}
            className="min-w-0 flex-1 bg-transparent py-1.5 text-base outline-none"
          />
          <button
            type="button"
            aria-label="Close search"
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-muted hover:bg-hover focus-visible:outline-2 focus-visible:outline-neutral-500"
            onClick={onClose}
          >
            <X className="h-5 w-5" />
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto p-2">
          {status && (
            <p role="status" className="px-2.5 py-2 text-sm text-muted">
              {status}
            </p>
          )}
          {term && q.isError && (
            <p role="alert" className="px-2.5 py-2 text-sm text-red-700 dark:text-red-400">
              {q.error.message}{" "}
              <button type="button" className="underline" onClick={() => void q.refetch()}>
                Retry
              </button>
            </p>
          )}
          <ul ref={list} id="chat-search-results" role="listbox" aria-label="Matching chats">
            {results.map((c, i) => (
              <li
                key={c.id}
                id={`chat-result-${c.id}`}
                role="option"
                aria-selected={i === active}
                onPointerMove={() => setIndex(i)}
              >
                <Link
                  href={chatHref(c.id)}
                  tabIndex={-1}
                  lang={detectLang(c.title ?? UNTITLED)}
                  className={cn("block truncate rounded-lg px-2.5 py-2 text-sm", i === active && "bg-hover")}
                  onClick={onNavigate}
                >
                  {c.title ?? UNTITLED}
                </Link>
              </li>
            ))}
          </ul>
          {term && q.hasNextPage && (
            <button
              type="button"
              className="w-full rounded-lg px-2.5 py-2 text-left text-sm text-muted hover:bg-hover focus-visible:outline-2 focus-visible:outline-neutral-500"
              disabled={q.isFetchingNextPage}
              onClick={() => void q.fetchNextPage()}
            >
              {q.isFetchingNextPage ? "Loading..." : "Load more"}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
