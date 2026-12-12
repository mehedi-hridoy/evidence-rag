"use client";

import { useQuery } from "@tanstack/react-query";
import { X } from "lucide-react";
import { getPassage } from "@/lib/api";
import type { Source } from "@/lib/chat-model";
import { Button } from "@/components/ui/button";

/** Right-hand pane showing the cited span between its surrounding context. */
export function SourcePane({ source, onClose }: { source: Source; onClose: () => void }) {
  const { document_id: docId, start_char: start, end_char: end } = source;
  const q = useQuery({
    queryKey: ["passage", docId, start, end],
    queryFn: () => getPassage(docId as string, start as number, end as number),
    enabled: docId !== null && start !== null && end !== null,
  });
  const path = source.heading_path?.length ? source.heading_path.join(" > ") : null;
  return (
    <aside
      aria-label="Source"
      className="flex w-96 shrink-0 flex-col gap-2 overflow-y-auto border-l border-neutral-200 p-3 text-sm dark:border-neutral-800"
    >
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <h2 className="truncate font-semibold">
            [{source.marker}] {q.data?.filename ?? source.filename ?? "Source"}
          </h2>
          {path && <p className="truncate text-xs text-neutral-500">{path}</p>}
        </div>
        <Button size="icon" variant="ghost" aria-label="Close source" onClick={onClose}>
          <X className="h-4 w-4" />
        </Button>
      </div>
      {q.isPending && q.fetchStatus !== "idle" && (
        <div role="status" aria-label="Loading passage" className="flex flex-col gap-2">
          <div className="h-3 animate-pulse rounded bg-neutral-200 dark:bg-neutral-700" />
          <div className="h-3 w-5/6 animate-pulse rounded bg-neutral-200 dark:bg-neutral-700" />
          <div className="h-3 w-2/3 animate-pulse rounded bg-neutral-200 dark:bg-neutral-700" />
        </div>
      )}
      {q.isError && (
        <div role="alert" className="rounded-md bg-red-100 px-3 py-2 text-xs text-red-900">
          {q.error instanceof Error ? q.error.message : "Could not load the passage."}{" "}
          <button type="button" className="underline" onClick={() => void q.refetch()}>
            Retry
          </button>
        </div>
      )}
      {q.data && (
        <p className="whitespace-pre-wrap leading-relaxed">
          <span className="text-neutral-500">{q.data.before}</span>
          <mark className="bg-yellow-200 text-inherit dark:bg-yellow-700/60">{q.data.text}</mark>
          <span className="text-neutral-500">{q.data.after}</span>
        </p>
      )}
    </aside>
  );
}
