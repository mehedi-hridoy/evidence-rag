"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import type { Source } from "@/lib/chat-model";
import { REASONS, found, strip, type Found, type Reason } from "@/lib/found";
import { fmtMs } from "@/lib/pipeline";
import { LIVE_PATH } from "@/lib/routes";
import { cn } from "@/lib/utils";
import { getTrace } from "@/lib/workbench-api";

const LOOK: Record<Reason, { title: string; color: string }> = {
  section: { title: "The section", color: "bg-viz-1" },
  word: { title: "Rare word", color: "bg-amber-500" },
  meaning: { title: "Close in meaning", color: "bg-viz-3" },
  between: { title: "In between", color: "bg-viz-4" },
  second_look: { title: "Second look", color: "bg-viz-3" },
};
const look = (r: Reason | null) => (r ? LOOK[r] : { title: "Read", color: "bg-viz-3" });

/** A PDF without bookmarks can give a whole paragraph as its title. */
const short = (t: string) => (t.length > 70 ? `${t.slice(0, 70).trimEnd()}...` : t);

function explain(reason: Reason, f: Found): string {
  const reads = f.reads.filter((r) => r.reason === reason);
  const titles = [...new Set(reads.map((r) => r.heading).filter(Boolean))];
  switch (reason) {
    case "section":
      return titles.length === 1
        ? `The question is about “${short(titles[0] ?? "")}”, so as much of that part as fits was read.`
        : "The question is about one part of the document, so as much of that part as fits was read.";
    case "word":
      return "A word of the question is in only a few places. Those were read, however different the rest is.";
    case "meaning":
      return "Their meaning is closest to the question, even in other words.";
    case "between":
      return "They stand between two passages that were chosen, so the text reads on.";
    case "second_look":
      return "The first passages did not hold the answer, so the search went on.";
  }
}

function Strip({ f, cited, onOpen }: { f: Found; cited: Set<string>; onOpen: (s: Source) => void }) {
  const cells = strip(f);
  if (cells.length === 0) return null;
  return (
    <div className="mt-3">
      <div role="group" aria-label="Your documents from start to end" className="flex h-9 gap-px">
        {cells.map((r, i) =>
          r ? (
            <button
              key={i}
              type="button"
              aria-label={`${look(r.reason).title}: open passage ${r.source.marker}`}
              title={[look(r.reason).title, r.source.heading_path?.join(", ")].filter(Boolean).join(": ")}
              className={cn(
                "min-w-0 flex-1 rounded-xs hover:opacity-80 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-neutral-500",
                look(r.reason).color,
                !cited.has(r.source.marker) && "mt-3",
              )}
              onClick={() => onOpen(r.source)}
            />
          ) : (
            <span key={i} className="mt-3 min-w-0 flex-1 rounded-xs bg-hover" />
          ),
        )}
      </div>
      <div className="mt-1 flex justify-between text-xs text-muted">
        <span>Start</span>
        <span>Tall bars are quoted in the answer</span>
        <span>End</span>
      </div>
    </div>
  );
}

/** What the search did for one answer, in the words of a reader. */
export function HowFound({
  traceId,
  cited,
  flagged,
  onOpen,
}: {
  traceId: string;
  /** Markers in the answer. */
  cited: Set<string>;
  /** Sentences their passage did not back. */
  flagged: number;
  onOpen: (s: Source) => void;
}) {
  const q = useQuery({
    queryKey: ["found", traceId],
    queryFn: async () => found(await getTrace(traceId)),
    staleTime: Infinity,
  });
  if (q.isPending) return <p role="status" className="mt-3 text-sm text-muted">Loading the steps...</p>;
  if (q.isError) return <p role="alert" className="mt-3 text-sm">The steps could not be loaded.</p>;
  const f = q.data;
  const whole = f.total > 0 && f.reads.length === f.total;
  const took = [
    f.ms.search !== null && `search ${fmtMs(f.ms.search)}`,
    f.ms.write !== null && f.ms.write > 0 && `writing ${fmtMs(f.ms.write)}`,
    f.ms.check !== null && `checking ${fmtMs(f.ms.check)}`,
  ].filter(Boolean);
  return (
    <section aria-label="How this answer was found" className="mt-3 rounded-2xl border border-line p-4 text-sm leading-6">
      <p>
        {f.reads.length === 0
          ? "No passage was read for this answer."
          : f.total > 0
            ? whole
              ? `Your documents are short, so all ${f.total} passages were read.`
              : `Read ${f.reads.length} of ${f.total} passages before answering.`
            : `Read ${f.reads.length} passages before answering.`}
      </p>
      {f.searched && <p className="mt-1 text-muted">Searched for: {f.searched}</p>}
      <Strip f={f} cited={cited} onOpen={onOpen} />
      <dl className="mt-3 space-y-2">
        {REASONS.filter((r) => !whole && f.reads.some((x) => x.reason === r)).map((r) => (
          <div key={r} className="sm:flex sm:gap-2.5">
            <dt className="flex shrink-0 items-start gap-2 sm:w-44">
              <span aria-hidden="true" className={cn("mt-1.5 h-3 w-3 shrink-0 rounded-xs", LOOK[r].color)} />
              <span>
                {LOOK[r].title} <span className="text-muted">({f.reads.filter((x) => x.reason === r).length})</span>
              </span>
            </dt>
            <dd className="text-muted max-sm:pl-5">{explain(r, f)}</dd>
          </div>
        ))}
      </dl>
      <p className="mt-3 border-t border-line pt-3 text-muted">
        {f.unchecked && "The sentences of this answer could not be checked. "}
        {f.claims > 0 &&
          !f.unchecked &&
          `A second step compared ${f.claims === 1 ? "the statement" : `${f.claims} statements`} with the quoted passages: ${
            flagged > 0 ? `${flagged} could not be confirmed.` : f.claims === 1 ? "it is backed." : "all are backed."
          } `}
        {took.length > 0 && `Time: ${took.join(", ")}. `}
        <Link href={LIVE_PATH} className="underline underline-offset-4">
          See the whole system
        </Link>
      </p>
    </section>
  );
}
