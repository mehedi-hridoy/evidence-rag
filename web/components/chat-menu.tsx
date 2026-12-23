"use client";

import { MoreHorizontal, Pencil, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { cn } from "@/lib/utils";

const MENU_WIDTH = 160;
const MENU_HEIGHT = 88;

const item =
  "flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-sm hover:bg-hover focus-visible:bg-hover focus-visible:outline-none";

/**
 * The "..." button of a chat row and its menu. The menu is fixed and in `document.body`, so the
 * scrolling chat list cannot clip it.
 */
export function ChatMenu({
  buttonRef,
  describedBy,
  alwaysVisible,
  onRename,
  onDelete,
}: {
  buttonRef: React.RefObject<HTMLButtonElement | null>;
  /** Id of the chat's title: tells the identical buttons apart. */
  describedBy: string;
  /** The open chat. Touch screens always show the button. */
  alwaysVisible: boolean;
  onRename: () => void;
  onDelete: () => void;
}) {
  const [at, setAt] = useState<{ top: number; left: number } | null>(null);
  const menu = useRef<HTMLDivElement>(null);
  const open = at !== null;

  useEffect(() => {
    if (!open) return;
    menu.current?.querySelector<HTMLElement>('[role="menuitem"]')?.focus();
    const close = () => setAt(null);
    const outside = (e: Event) => {
      const target = e.target as Node;
      if (!menu.current?.contains(target) && !buttonRef.current?.contains(target)) close();
    };
    document.addEventListener("pointerdown", outside);
    window.addEventListener("resize", close);
    document.addEventListener("scroll", close, true);
    return () => {
      document.removeEventListener("pointerdown", outside);
      window.removeEventListener("resize", close);
      document.removeEventListener("scroll", close, true);
    };
  }, [open, buttonRef]);

  const toggle = () => {
    if (open) return setAt(null);
    const r = buttonRef.current!.getBoundingClientRect();
    const below = r.bottom + 4;
    setAt({
      top: below + MENU_HEIGHT > window.innerHeight ? r.top - 4 - MENU_HEIGHT : below,
      left: Math.max(8, Math.min(r.left, window.innerWidth - MENU_WIDTH - 8)),
    });
  };
  const dismiss = () => {
    setAt(null);
    buttonRef.current?.focus();
  };
  const choose = (action: () => void) => {
    dismiss();
    action();
  };

  const onKeyDown = (e: React.KeyboardEvent) => {
    const items = [...menu.current!.querySelectorAll<HTMLElement>('[role="menuitem"]')];
    const i = items.indexOf(document.activeElement as HTMLElement);
    const to = {
      ArrowDown: i + 1,
      ArrowUp: i - 1,
      Home: 0,
      End: items.length - 1,
    }[e.key];
    if (to !== undefined) {
      e.preventDefault();
      items[(to + items.length) % items.length].focus();
    } else if (e.key === "Escape" || e.key === "Tab") {
      e.preventDefault();
      e.stopPropagation(); // not also the phone drawer
      dismiss();
    }
  };

  return (
    <>
      <button
        ref={buttonRef}
        type="button"
        aria-label="Chat options"
        aria-describedby={describedBy}
        aria-haspopup="menu"
        aria-expanded={open}
        title="Chat options"
        onClick={toggle}
        className={cn(
          "mr-1 flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-muted hover:text-foreground focus-visible:outline-2 focus-visible:outline-neutral-500",
          !alwaysVisible &&
            "[@media(hover:hover)]:opacity-0 [@media(hover:hover)]:focus-visible:opacity-100 [@media(hover:hover)]:group-hover:opacity-100 [@media(hover:hover)]:group-focus-within:opacity-100 [@media(hover:hover)]:aria-expanded:opacity-100",
        )}
      >
        <MoreHorizontal className="h-4 w-4" />
      </button>
      {at &&
        createPortal(
          <div
            ref={menu}
            role="menu"
            aria-label="Chat options"
            onKeyDown={onKeyDown}
            style={{ top: at.top, left: at.left, width: MENU_WIDTH }}
            className="fixed z-50 rounded-xl border border-line bg-popover p-1 shadow-lg"
          >
            <button type="button" role="menuitem" tabIndex={-1} className={item} onClick={() => choose(onRename)}>
              <Pencil className="h-4 w-4" /> Rename
            </button>
            <button
              type="button"
              role="menuitem"
              tabIndex={-1}
              className={cn(item, "text-red-700 dark:text-red-400")}
              onClick={() => choose(onDelete)}
            >
              <Trash2 className="h-4 w-4" /> Delete
            </button>
          </div>,
          document.body,
        )}
    </>
  );
}
