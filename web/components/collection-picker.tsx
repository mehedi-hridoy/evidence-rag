"use client";

import { Check, ChevronDown } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { Collection } from "@/lib/api";
import { cn } from "@/lib/utils";
import { SampleTag } from "@/components/sample-tag";

const MAX_LIST = 208;
/** Search box, padding and gap around the list. */
const CHROME = 72;

/** Open towards the side with room, so the shell (overflow hidden) does not cut the list off. */
function placeList(trigger: DOMRect, viewport: number) {
  const below = viewport - trigger.bottom;
  const up = below < MAX_LIST + CHROME && trigger.top > below;
  const room = (up ? trigger.top : below) - CHROME;
  return { up, height: Math.max(80, Math.min(MAX_LIST, room)) };
}

/** Past this many collections the list gets a search box. */
export const SEARCH_FROM = 8;

/** Which collection a new chat asks about. A disclosure with a plain list of buttons. */
export function CollectionPicker({
  collections,
  selectedId,
  newName = null,
  onSelect,
}: {
  collections: Collection[];
  selectedId: string | null;
  /** Attached files can start a collection of this name; selected while `selectedId` is null. */
  newName?: string | null;
  /** Null picks the new collection. */
  onSelect: (id: string | null) => void;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [place, setPlace] = useState({ up: false, height: MAX_LIST });
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const current = collections.find((c) => c.id === selectedId);
  const label = current?.name ?? (newName !== null ? `New: ${newName}` : null);
  const searchable = collections.length >= SEARCH_FROM;
  const shown = collections.filter((c) =>
    c.name.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()),
  );

  useEffect(() => {
    if (!open) return;
    root.current?.querySelector<HTMLElement>("input, [aria-pressed='true'], li button")?.focus();
    const outside = (e: PointerEvent) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open]);

  const close = () => {
    setOpen(false);
    setQuery("");
    trigger.current?.focus();
  };

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (!open) return;
    if (e.key === "Escape") {
      e.stopPropagation();
      close();
    }
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const options = [...(root.current?.querySelectorAll<HTMLElement>("li button") ?? [])];
      const at = options.indexOf(document.activeElement as HTMLElement);
      const next = e.key === "ArrowDown" ? at + 1 : at - 1;
      options[(next + options.length) % options.length]?.focus();
    }
  };

  return (
    <div ref={root} className="relative min-w-0" onKeyDown={onKeyDown}>
      <button
        ref={trigger}
        type="button"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label={`Collection: ${label ?? "none selected"}${current?.sample ? " (sample)" : ""}`}
        className="flex h-9 max-w-full items-center gap-1 rounded-full border border-line px-3 text-sm text-muted hover:bg-hover focus-visible:outline-2 focus-visible:outline-neutral-500"
        onClick={(e) => {
          if (open) return close();
          const viewport = window.visualViewport?.height ?? window.innerHeight;
          setPlace(placeList(e.currentTarget.getBoundingClientRect(), viewport));
          setOpen(true);
        }}
      >
        <span className="truncate">{label ?? "Choose a collection"}</span>
        {current?.sample && <SampleTag />}
        <ChevronDown className="h-4 w-4 shrink-0" />
      </button>
      {open && (
        <div
          role="dialog"
          aria-label="Choose a collection"
          className={cn(
            "absolute left-0 z-20 w-72 max-w-[calc(100vw-4rem)] rounded-2xl border border-line bg-popover p-1.5 shadow-lg",
            place.up ? "bottom-full mb-2" : "top-full mt-2",
          )}
        >
          {searchable && (
            <input
              aria-label="Search collections"
              placeholder="Search collections"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              className="mb-1 w-full rounded-lg bg-transparent px-2.5 py-2 text-base outline-none md:text-sm"
            />
          )}
          <ul className="overflow-y-auto" style={{ maxHeight: place.height }}>
            {newName !== null && query === "" && (
              <li>
                <button
                  type="button"
                  aria-pressed={selectedId === null}
                  className="flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-sm hover:bg-hover focus-visible:bg-hover focus-visible:outline-none"
                  onClick={() => {
                    onSelect(null);
                    close();
                  }}
                >
                  <span className="min-w-0 flex-1 truncate">New: {newName}</span>
                  <Check
                    className={cn("h-4 w-4 shrink-0", selectedId !== null && "invisible")}
                    aria-hidden="true"
                  />
                </button>
              </li>
            )}
            {shown.map((c) => (
              <li key={c.id}>
                <button
                  type="button"
                  aria-pressed={c.id === selectedId}
                  className="flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-sm hover:bg-hover focus-visible:bg-hover focus-visible:outline-none"
                  onClick={() => {
                    onSelect(c.id);
                    close();
                  }}
                >
                  <span className="min-w-0 flex-1 truncate">{c.name}</span>
                  {c.sample && <SampleTag />}
                  {c.active_build_id === null && (
                    <span className="shrink-0 text-xs text-muted">no index</span>
                  )}
                  <Check
                    className={cn("h-4 w-4 shrink-0", c.id !== selectedId && "invisible")}
                    aria-hidden="true"
                  />
                </button>
              </li>
            ))}
          </ul>
          {shown.length === 0 && <p className="px-2.5 py-2 text-sm text-muted">No match.</p>}
        </div>
      )}
    </div>
  );
}
