"use client";

import Link from "next/link";
import { PanelLeft, SquarePen } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { newChatPath } from "@/lib/routes";
import { SIDEBAR_KEY, SIDEBAR_WIDTH_KEY, useStored } from "@/lib/use-stored";
import { cn } from "@/lib/utils";
import { AppSidebar } from "@/components/app-sidebar";
import { ResizeHandle, usePanelWidth } from "@/components/resize-handle";
import { SearchDialog } from "@/components/search-dialog";

const iconButton =
  "flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-muted hover:bg-hover focus-visible:outline-2 focus-visible:outline-neutral-500";

/**
 * Sidebar, slim top bar and content. Desktop: the sidebar collapses (remembered). Phone width: it is
 * a drawer that closes on selection, on the backdrop and with Escape.
 */
export function AppShell({
  title,
  selectedId = null,
  children,
}: {
  title?: string;
  /** Conversation highlighted in the sidebar. */
  selectedId?: string | null;
  children: React.ReactNode;
}) {
  const [stored, setStored] = useStored(SIDEBAR_KEY);
  const collapsed = stored === "1";
  const width = usePanelWidth(SIDEBAR_WIDTH_KEY, { min: 200, max: 480, initial: 260 });
  const [drawer, setDrawer] = useState(false);
  const [search, setSearch] = useState(false);
  const opener = useRef<HTMLButtonElement>(null);
  const aside = useRef<HTMLElement>(null);

  // Here, not in the sidebar: a collapsed sidebar is `display: none`.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.altKey || e.shiftKey || e.key.toLowerCase() !== "k") return;
      e.preventDefault();
      // Never a second modal on top of an open one.
      if (document.querySelector('[aria-modal="true"]')) return;
      setSearch(true);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    if (!drawer) return;
    const button = opener.current;
    aside.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setDrawer(false);
    // Growing past phone width turns the drawer into the plain sidebar again.
    const wide = window.matchMedia?.("(min-width: 768px)");
    const onWide = () => wide?.matches && setDrawer(false);
    window.addEventListener("keydown", onKey);
    wide?.addEventListener("change", onWide);
    return () => {
      window.removeEventListener("keydown", onKey);
      wide?.removeEventListener("change", onWide);
      // Not until the content behind the drawer has lost `inert`.
      setTimeout(() => button?.focus());
    };
  }, [drawer]);

  return (
    <div data-shell className="flex h-dvh overflow-hidden">
      {drawer && (
        <div
          aria-hidden="true"
          data-testid="drawer-backdrop"
          className="fixed inset-0 z-30 bg-black/50 md:hidden"
          onClick={() => setDrawer(false)}
        />
      )}
      <aside
        ref={aside}
        id="app-sidebar"
        tabIndex={-1}
        data-open={drawer}
        data-collapsed={collapsed}
        style={{ "--panel": `${width.width}px` } as React.CSSProperties}
        className={cn(
          "relative w-[260px] shrink-0 bg-sidebar outline-none md:w-(--panel)",
          "max-md:fixed max-md:inset-y-0 max-md:left-0 max-md:z-40 max-md:transition-[translate,visibility] max-md:duration-200",
          // `invisible` also takes the closed drawer out of the tab order.
          !drawer && "max-md:invisible max-md:-translate-x-full",
          collapsed && "md:hidden",
        )}
      >
        <AppSidebar
          selectedId={selectedId}
          onNavigate={() => setDrawer(false)}
          onSearch={() => setSearch(true)}
          onCollapse={() => {
            if (drawer) setDrawer(false);
            else setStored("1");
          }}
        />
        <ResizeHandle
          panel={width}
          side="left"
          label="Resize sidebar"
          controls="app-sidebar"
          className="absolute inset-y-0 -right-1 mx-0 max-md:hidden"
        />
      </aside>
      {search && (
        <SearchDialog
          onClose={() => setSearch(false)}
          onNavigate={() => {
            setSearch(false);
            setDrawer(false);
          }}
        />
      )}
      <div className="flex min-w-0 flex-1 flex-col" inert={drawer}>
        <header className="flex h-12 shrink-0 items-center gap-1 px-2">
          <button
            ref={opener}
            type="button"
            className={cn(iconButton, "md:hidden")}
            aria-label="Open sidebar"
            aria-controls="app-sidebar"
            aria-expanded={drawer}
            onClick={() => setDrawer(true)}
          >
            <PanelLeft className="h-5 w-5" />
          </button>
          {collapsed && (
            <>
              <button
                type="button"
                className={cn(iconButton, "max-md:hidden")}
                aria-label="Show sidebar"
                title="Show sidebar"
                aria-controls="app-sidebar"
                aria-expanded={false}
                onClick={() => setStored("0")}
              >
                <PanelLeft className="h-5 w-5" />
              </button>
              <Link
                href={newChatPath}
                className={cn(iconButton, "max-md:hidden")}
                aria-label="New chat"
                title="New chat"
              >
                <SquarePen className="h-5 w-5" />
              </Link>
            </>
          )}
          <h1 className="min-w-0 truncate px-2 text-base font-medium">{title ?? "New chat"}</h1>
        </header>
        <main className="flex min-h-0 flex-1">{children}</main>
      </div>
    </div>
  );
}
