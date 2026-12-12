"use client";

import { useInfiniteQuery } from "@tanstack/react-query";
import { MessageSquarePlus } from "lucide-react";
import { listConversations } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";

export function ConversationList({
  collectionId,
  selectedId,
  onSelect,
}: {
  collectionId: string;
  selectedId: string | null;
  onSelect: (id: string | null) => void;
}) {
  const q = useInfiniteQuery({
    queryKey: ["conversations"],
    queryFn: ({ pageParam }) => listConversations(pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
  });
  // The API lists across collections; show this collection's conversations only.
  const items = (q.data?.pages.flatMap((p) => p.items) ?? []).filter(
    (c) => c.collection_id === collectionId,
  );

  return (
    <nav
      aria-label="Conversations"
      className="flex w-60 shrink-0 flex-col gap-2 overflow-y-auto border-r border-neutral-200 p-3 dark:border-neutral-800"
    >
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-semibold">Conversations</h2>
        <Button size="icon" variant="ghost" aria-label="New conversation" onClick={() => onSelect(null)}>
          <MessageSquarePlus className="h-4 w-4" />
        </Button>
      </div>
      {q.isPending && (
        <div role="status" aria-label="Loading conversations" className="flex flex-col gap-1">
          {[0, 1, 2].map((i) => (
            <div key={i} className="h-6 animate-pulse rounded bg-neutral-200 dark:bg-neutral-800" />
          ))}
        </div>
      )}
      {q.isError && (
        <p role="alert" className="text-xs text-red-600">
          {q.error instanceof Error ? q.error.message : "Could not load conversations."}{" "}
          <button type="button" className="underline" onClick={() => void q.refetch()}>
            Retry
          </button>
        </p>
      )}
      {q.isSuccess && items.length === 0 && (
        <p className="text-xs text-neutral-500">No conversations yet.</p>
      )}
      <ul className="flex flex-col gap-1">
        {items.map((c) => (
          <li key={c.id}>
            <button
              onClick={() => onSelect(c.id)}
              aria-current={c.id === selectedId ? "true" : undefined}
              className={cn(
                "w-full truncate rounded-md px-2 py-1 text-left text-sm",
                c.id === selectedId
                  ? "bg-neutral-100 dark:bg-neutral-800"
                  : "hover:bg-neutral-50 dark:hover:bg-neutral-900",
              )}
              title={c.title ?? "Untitled"}
            >
              {c.title ?? "Untitled"}
            </button>
          </li>
        ))}
      </ul>
      {q.hasNextPage && (
        <Button
          size="sm"
          variant="outline"
          disabled={q.isFetchingNextPage}
          onClick={() => void q.fetchNextPage()}
        >
          {q.isFetchingNextPage ? "Loading..." : "Load more"}
        </Button>
      )}
    </nav>
  );
}
