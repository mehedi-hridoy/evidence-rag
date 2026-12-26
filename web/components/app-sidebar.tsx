"use client";

import Link from "next/link";
import { useInfiniteQuery } from "@tanstack/react-query";
import { ChartNoAxesColumn, FileText, PanelLeftClose, Search, SquarePen, Waypoints } from "lucide-react";
import { listConversations } from "@/lib/api";
import { groupByDate } from "@/lib/group-conversations";
import { LIVE_PATH, RESULTS_PATH, newChatPath, PRIVACY_PATH } from "@/lib/routes";
import { cn } from "@/lib/utils";
import { AccountControls } from "@/components/account-controls";
import { ChatRow } from "@/components/chat-row";
import { DeleteMyData } from "@/components/delete-my-data";
import { useLeaveDemo } from "@/components/demo-gate";
import { REPO } from "@/components/welcome";

const row =
  "flex items-center gap-2 rounded-lg px-2.5 py-2 text-sm hover:bg-hover focus-visible:outline-2 focus-visible:outline-neutral-500";

/** New chat, chats from every collection grouped by date, and the two other areas of the app. */
export function AppSidebar({
  selectedId,
  onNavigate,
  onCollapse,
  onSearch,
}: {
  selectedId: string | null;
  /** Called when any link is followed (closes the phone drawer). */
  onNavigate: () => void;
  onCollapse: () => void;
  onSearch: () => void;
}) {
  // Set only on the public demo.
  const leaveDemo = useLeaveDemo();
  const q = useInfiniteQuery({
    queryKey: ["conversations"],
    queryFn: ({ pageParam }) => listConversations(pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
  });
  const groups = groupByDate(q.data?.pages.flatMap((p) => p.items) ?? []);

  return (
    <div className="flex h-full flex-col gap-1 p-2">
      <div className="flex items-center justify-between pl-2.5">
        <span className="text-sm font-semibold">EvidenceRAG</span>
        <button
          type="button"
          className="flex h-9 w-9 items-center justify-center rounded-lg text-muted hover:bg-hover focus-visible:outline-2 focus-visible:outline-neutral-500"
          aria-label="Close sidebar"
          title="Close sidebar"
          onClick={onCollapse}
        >
          <PanelLeftClose className="h-5 w-5" />
        </button>
      </div>
      <Link href={newChatPath} className={row} onClick={onNavigate}>
        <SquarePen className="h-4 w-4" /> New chat
      </Link>
      <button type="button" className={row} onClick={onSearch} aria-keyshortcuts="Control+K Meta+K">
        <Search className="h-4 w-4" /> Search chats
      </button>

      <nav aria-label="Conversations" className="mt-3 min-h-0 flex-1 overflow-y-auto">
        {q.isPending && (
          <div role="status" aria-label="Loading conversations" className="flex flex-col gap-2 px-2.5">
            {[0, 1, 2].map((i) => (
              <div key={i} className="h-5 animate-pulse rounded bg-hover" />
            ))}
          </div>
        )}
        {q.isError && (
          <p role="alert" className="px-2.5 text-xs text-red-700 dark:text-red-400">
            {q.error instanceof Error ? q.error.message : "Could not load conversations."}{" "}
            <button type="button" className="underline" onClick={() => void q.refetch()}>
              Retry
            </button>
          </p>
        )}
        {q.isSuccess && groups.length === 0 && (
          <p className="px-2.5 text-xs text-muted">No conversations yet.</p>
        )}
        {groups.map((g) => (
          <section key={g.label} className="mb-4">
            <h2 className="px-2.5 pb-1 text-xs font-medium text-muted">{g.label}</h2>
            <ul>
              {g.items.map((c) => (
                <ChatRow
                  key={c.id}
                  chat={c}
                  selected={c.id === selectedId}
                  onNavigate={onNavigate}
                />
              ))}
            </ul>
          </section>
        ))}
        {q.hasNextPage && (
          <button
            type="button"
            className={cn(row, "w-full text-muted")}
            disabled={q.isFetchingNextPage}
            onClick={() => void q.fetchNextPage()}
          >
            {q.isFetchingNextPage ? "Loading..." : "Load more"}
          </button>
        )}
      </nav>

      <nav aria-label="Main" className="flex flex-col">
        <Link href="/collections" className={row} onClick={onNavigate}>
          <FileText className="h-4 w-4" /> Documents
        </Link>
        <Link href={LIVE_PATH} className={row} onClick={onNavigate}>
          <Waypoints className="h-4 w-4" /> How it works
        </Link>
        {!leaveDemo && (
          <Link href={RESULTS_PATH} className={row} onClick={onNavigate}>
            <ChartNoAxesColumn className="h-4 w-4" /> Test results
          </Link>
        )}
      </nav>
      {leaveDemo && (
        <>
          <a
            className="self-start rounded-lg px-2.5 py-2 text-xs text-muted hover:bg-hover focus-visible:outline-2 focus-visible:outline-neutral-500"
            href={REPO}
            target="_blank"
            rel="noreferrer"
          >
            Source code
          </a>
          <Link
            className="self-start rounded-lg px-2.5 py-2 text-xs text-muted hover:bg-hover focus-visible:outline-2 focus-visible:outline-neutral-500"
            href={PRIVACY_PATH}
          >
            Privacy
          </Link>
          <AccountControls />
          <DeleteMyData onDeleted={leaveDemo} />
        </>
      )}
    </div>
  );
}
