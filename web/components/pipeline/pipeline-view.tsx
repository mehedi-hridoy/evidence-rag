"use client";

import { AlertTriangle, Check, LoaderCircle, Minus } from "lucide-react";
import { useMemo, useState, type ReactNode } from "react";
import { isAbstain, type Source } from "@/lib/chat-model";
import { detectLang } from "@/lib/lang";
import { checkSummary, fmtMs, hasSearched, isFixedReply, type Candidate, type Pipeline } from "@/lib/pipeline";
import { useSimilarities } from "@/lib/use-pipeline";
import { cn } from "@/lib/utils";
import { MarkdownText } from "@/components/markdown-text";
import { TimeBar } from "@/components/time-bar";
import { PassageMap } from "./passage-map";

/** "ended": it stopped in this step. */
type State = "waiting" | "active" | "done" | "ended";

function Step({
  title,
  state,
  ms = null,
  children,
}: {
  title: string;
  state: State;
  ms?: number | null;
  children?: ReactNode;
}) {
  return (
    <li data-state={state} className="relative pb-5 pl-8 last:pb-0 [&:last-child>.rail]:hidden">
      <span aria-hidden="true" className="rail absolute top-6 bottom-0 left-[9px] w-0.5 bg-line" />
      <span
        aria-hidden="true"
        className={cn(
          "absolute top-0.5 left-0 flex h-5 w-5 items-center justify-center rounded-full",
          state === "done" && "bg-foreground text-background",
          state === "ended" && "bg-hover text-foreground",
          state === "active" && "text-viz",
          state === "waiting" && "border-2 border-line",
        )}
      >
        {state === "done" && <Check className="h-3 w-3" strokeWidth={3} />}
        {state === "ended" && <Minus className="h-3 w-3" strokeWidth={3} />}
        {state === "active" && <LoaderCircle className="h-5 w-5 animate-spin motion-reduce:animate-none" />}
      </span>
      <h2 className={cn("flex items-baseline justify-between gap-3 font-medium", state === "waiting" && "text-muted")}>
        {title}
        {state === "active" && <span className="sr-only">(in progress)</span>}
        {ms !== null && <span className="text-sm font-normal text-muted tabular-nums">{fmtMs(ms)}</span>}
      </h2>
      {state !== "waiting" && <div className="mt-1 text-sm">{children}</div>}
    </li>
  );
}

const where = (c: Candidate) => [c.filename, ...c.heading.slice(-1)].join(", ");

function Chosen({ chosen, active, onPoint }: { chosen: Candidate[]; active: string | null; onPoint: (m: string | null) => void }) {
  return (
    <ul className="mt-2 space-y-1">
      {chosen.map((c) => (
        <li key={c.chunkId}>
          <button
            type="button"
            aria-pressed={active === c.marker}
            className="flex w-full items-center gap-2 rounded-lg px-1.5 py-1 text-left hover:bg-hover focus-visible:outline-2 focus-visible:outline-neutral-500 aria-pressed:bg-hover"
            onClick={() => onPoint(active === c.marker ? null : c.marker)}
          >
            <span className="w-7 shrink-0 rounded-full bg-evidence text-center text-xs leading-5 font-medium text-evidence-ink">
              {c.marker}
            </span>
            <span className="min-w-0 flex-1 truncate" lang={detectLang(where(c))}>
              {where(c)}
            </span>
          </button>
          {active === c.marker && (
            <p className="px-1.5 pt-0.5 pb-1.5 pl-10.5 text-muted" lang={detectLang(c.preview)}>
              {c.preview}...
            </p>
          )}
        </li>
      ))}
    </ul>
  );
}

function CheckResult({ p }: { p: Pipeline }) {
  if (p.outcome === "cancelled") return <p className="text-muted">You stopped the answer, so nothing was checked.</p>;
  if (p.outcome === "failed") return <p className="text-muted">The answer failed, so nothing was checked.</p>;
  if (p.text === "") return <p className="text-muted">The chat was removed, so the result is not shown.</p>;
  if (isAbstain({ role: "assistant", text: p.text, finishReason: p.finishReason })) {
    return <p className="text-muted">The answer says that nothing was found, so there is nothing to check.</p>;
  }
  const { supported, total } = checkSummary(p);
  if (total === 0) return <p className="text-muted">{p.checkError || p.sentences.length > 0 ? "The check was not available for this answer." : "No check was recorded for this answer."}</p>;
  const all = supported === total;
  const flagged = p.sentences.filter((s) => s.verdict !== null && s.verdict !== "supported");
  return (
    <>
      <p className="flex items-start gap-1.5">
        {all ? <Check className="mt-0.5 h-4 w-4 shrink-0" /> : <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />}
        {total === 1
          ? `The statement is ${all ? "" : "not "}backed by the passage it cites.`
          : `${supported} of ${total} statements are backed by the passages they cite.`}
      </p>
      {flagged.length > 0 && total > 1 && (
        <details className="mt-1 text-muted">
          <summary className="cursor-pointer rounded focus-visible:outline-2 focus-visible:outline-neutral-500">
            Show the {flagged.length === 1 ? "one that is" : `${flagged.length} that are`} not
          </summary>
          <ul className="mt-1 list-disc space-y-1 pl-5">
            {flagged.map((s) => (
              <li key={s.start}>{p.text.slice(s.start, s.end)}</li>
            ))}
          </ul>
        </details>
      )}
    </>
  );
}

/** One question on its way through the system: the map beside the steps. Live and replay alike. */
export function PipelineView({ p }: { p: Pipeline }) {
  const [point, setPoint] = useState<string | null>(null);
  const map = useSimilarities(p);
  const chosen = useMemo(
    () => p.candidates.filter((c) => c.marker).sort((a, b) => Number(a.marker!.slice(1)) - Number(b.marker!.slice(1))),
    [p.candidates],
  );
  const sources = useMemo(
    () =>
      Object.fromEntries(
        chosen.map((c): [string, Source] => [
          c.marker!,
          { marker: c.marker!, chunk_id: c.chunkId, document_id: c.chunkId, filename: c.filename, start_char: 0, end_char: 0 },
        ]),
      ),
    [chosen],
  );
  if (isFixedReply(p)) {
    return <p className="text-muted">This was a greeting or similar, so it got a fixed reply. Nothing was searched and no model ran.</p>;
  }

  if (p.finishReason === "general") {
    return (
      <p className="text-muted">
        This message was not about your documents, so no passages were used. The model answered from what it already knows.
      </p>
    );
  }

  const order = ["rewrite", "search", "read", "write", "done"];
  const at = order.indexOf(p.stage);
  const state = (from: number, to = from): State => (at > to ? "done" : at >= from ? "active" : "waiting");
  const marker = chosen.some((c) => c.marker === point) ? point : null;
  const toggle = (m: string | null) => setPoint((was) => (was === m ? null : m));
  const total = map.data?.total;
  const sampled = total !== undefined && map.data!.chunk_ids.length < total;
  const cut = p.outcome === "cancelled" || p.outcome === "failed";
  const nothingRecorded = at === 4 && !hasSearched(p);
  const tokens = chosen.reduce((n, c) => n + c.tokens, 0);
  const wrote = p.text !== "";
  const { times } = p;
  return (
    <div className={cn("grid gap-x-10 gap-y-6", !p.overview && "lg:grid-cols-[minmax(0,11fr)_minmax(0,10fr)]")}>
      {!p.overview && <figure className="mx-auto w-full max-w-xl lg:sticky lg:top-0 lg:self-start">
        <PassageMap
          map={map.data}
          candidates={p.candidates}
          searched={at >= 2 && hasSearched(p) && map.isSuccess}
          highlight={marker}
        />
        <figcaption className="mt-2 space-y-2 text-sm text-muted">
          <ul className="flex flex-wrap gap-x-4 gap-y-1">
            <li className="flex items-center gap-1.5">
              <span aria-hidden="true" className="h-3 w-3 rounded-full bg-foreground" /> Your question
            </li>
            <li className="flex items-center gap-1.5">
              <span aria-hidden="true" className="h-3 w-3 rounded-full border-[1.5px] border-evidence-ink bg-evidence" /> Given to the model
            </li>
            <li className="flex items-center gap-1.5">
              <span aria-hidden="true" className="h-2 w-2 rounded-full bg-viz" /> Found, not used
            </li>
            <li className="flex items-center gap-1.5">
              <span aria-hidden="true" className="h-1 w-1 rounded-full bg-muted" /> Every other passage
            </li>
          </ul>
          <p>
            Closer to the middle means closer in meaning. The distance is the real similarity score; the
            direction only keeps passages of one document together.
            {sampled && " Of the passages far away, only some are drawn."}
          </p>
          {map.isError && <p role="alert">The map could not be loaded. The steps still show what happened.</p>}
        </figcaption>
      </figure>}

      <div className="min-w-0">
      <ol>
        {(p.stage === "rewrite" || times.rewrite !== null || p.rewritten) && (
          <Step title="Make the question clear" state={state(0)} ms={times.rewrite}>
            {at === 0 ? (
              <p className="text-muted">Filling in what this question takes from the chat before it.</p>
            ) : p.rewritten ? (
              <p>
                Searched for <q lang={detectLang(p.rewritten)}>{p.rewritten}</q>
              </p>
            ) : (
              <p className="text-muted">It was clear already, so it stayed as it was.</p>
            )}
          </Step>
        )}
        <Step title={p.overview ? "Read across the document" : "Search the documents"} state={nothingRecorded ? "ended" : state(1)} ms={times.search}>
          {nothingRecorded ? (
            <p className="text-muted">It ended here, before a search result was recorded.</p>
          ) : at < 2 ? (
            <p className="text-muted">Comparing the question with every passage.</p>
          ) : p.candidates.length === 0 ? (
            <p>No passage was found.</p>
          ) : p.overview ? (
            <p>This was about the whole document, so passages were taken evenly from start to end instead of searched.</p>
          ) : (
            <p>
              {total ? `Compared the question with all ${total.toLocaleString("en")} passages` : "Compared the question with every passage"}{" "}
              and kept the {p.candidates.length} best.
            </p>
          )}
        </Step>
        {!nothingRecorded && (
        <Step title="Pick what the model may read" state={at < 2 ? "waiting" : "done"}>
          {chosen.length > 0 ? (
            <>
              <p>
                {p.overview ? `${chosen.length} passages` : `${chosen.length} of the ${p.candidates.length} fit in the space there is`} (
                {tokens.toLocaleString("en")} tokens).
              </p>
              <Chosen chosen={chosen} active={marker} onPoint={toggle} />
            </>
          ) : (
            <p>Nothing was given to the model.</p>
          )}
        </Step>
        )}
        {!nothingRecorded && (wrote || p.outcome === "running" || times.firstWord !== null || cut) && (
          <Step
            title="Write the answer"
            state={at === 4 && cut ? "ended" : state(2, 3)}
            ms={times.firstWord !== null && times.writing !== null ? times.firstWord + times.writing : null}
          >
            {!wrote && at === 2 && <p className="text-muted">The model is reading the passages.</p>}
            {wrote && (
              <div className="text-base leading-7" lang={detectLang(p.text)}>
                <MarkdownText text={p.text} sources={sources} activeMarker={marker} onOpenSource={(s) => toggle(s.marker)} />
              </div>
            )}
            {!wrote && at === 4 && p.outcome === "completed" && (
              <p className="text-muted">The chat was removed, so the answer is not shown.</p>
            )}
            {!wrote && at === 4 && cut && <p className="text-muted">It ended before the first word.</p>}
          </Step>
        )}
        {!nothingRecorded && !(cut && !wrote) && (
          <Step title="Check it against the passages" state={at < 4 ? "waiting" : cut ? "ended" : "done"} ms={times.check}>
            <CheckResult p={p} />
          </Step>
        )}
      </ol>
        {p.error && (
          <p role="alert" className="mt-4 text-sm text-red-700 dark:text-red-400">
            {p.error}
          </p>
        )}
        {at === 4 && times.firstWord !== null && (
          <section className="mt-6 border-t border-line pt-4">
            <h2 className="mb-2 font-medium">Where the time went</h2>
            <TimeBar
              parts={[
                { label: "searching", ms: (times.rewrite ?? 0) + (times.search ?? 0) },
                { label: "reading the passages", ms: times.firstWord },
                { label: "writing", ms: times.writing },
                { label: "checking", ms: times.check },
              ]}
            />
          </section>
        )}
      </div>
    </div>
  );
}
