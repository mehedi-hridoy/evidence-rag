"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import type { Source } from "@/lib/chat-model";
import { detectLang } from "@/lib/lang";
import { fromTrace } from "@/lib/pipeline";
import { getTrace } from "@/lib/workbench-api";

const SHOWN = 5;

/** The passages the search ranked highest, so a reader can check them without the model. */
export function ClosestPassages({ traceId, onOpen }: { traceId: string; onOpen: (source: Source) => void }) {
  const [open, setOpen] = useState(false);
  const q = useQuery({
    queryKey: ["closest", traceId],
    queryFn: async () => {
      const trace = await getTrace(traceId);
      const { overview, candidates } = fromTrace(trace, null);
      const passages = candidates
        .slice(0, SHOWN)
        .map((c) => ({ ...c, at: trace.chunks[c.chunkId] }))
        .filter((c) => c.at);
      return { overview, passages };
    },
    enabled: open,
    staleTime: Infinity,
  });
  return (
    <div className={open ? "w-full" : undefined}>
      <button
        type="button"
        aria-expanded={open}
        className="rounded-full border border-line px-3 py-1.5 text-sm text-foreground hover:bg-hover focus-visible:outline-2 focus-visible:outline-neutral-500"
        onClick={() => setOpen(!open)}
      >
        {open ? "Hide the closest passages" : "Show the closest passages"}
      </button>
      {open && q.isPending && <p role="status" className="mt-2 text-muted">Loading the passages...</p>}
      {open && q.isError && <p role="alert" className="mt-2">The passages could not be loaded.</p>}
      {open && q.data?.passages.length === 0 && <p className="mt-2 text-muted">The search found no passage.</p>}
      {open && q.data?.overview && (
        <p className="mt-2 text-muted">An overview is not a search. These are the first passages it read.</p>
      )}
      {open && q.data && q.data.passages.length > 0 && (
        <ol className="mt-2 divide-y divide-line rounded-2xl border border-line">
          {q.data.passages.map((c) => (
            <li key={c.chunkId}>
              <button
                type="button"
                className="block w-full px-4 py-2.5 text-left hover:bg-hover focus-visible:outline-2 focus-visible:outline-neutral-500"
                onClick={() =>
                  onOpen({
                    marker: c.marker ?? `#${c.rank}`,
                    chunk_id: c.chunkId,
                    document_id: c.at.document_id,
                    filename: c.filename,
                    start_char: c.at.start,
                    end_char: c.at.end,
                    heading_path: c.heading,
                  })
                }
              >
                <span className="block font-medium break-words text-foreground">
                  {[c.filename, ...c.heading.slice(-1)].join(", ")}
                </span>
                <span className="line-clamp-2 text-muted" lang={detectLang(c.preview)}>{c.preview}</span>
              </button>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
