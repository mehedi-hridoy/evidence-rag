"use client";

import { keepPreviousData, useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, Equal } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import {
  datasetName,
  outcomes,
  pct,
  points,
  setupRows,
  testSetKey,
  type Outcome,
  type SetupRow,
} from "@/lib/results";
import { runHref } from "@/lib/routes";
import { cn } from "@/lib/utils";
import {
  BUDGETS,
  getEvaluationSummary,
  listRuns,
  type AnswerCounts,
  type EvaluationSummary,
  type Setup,
  type TestSet,
} from "@/lib/workbench-api";
import { AppShell } from "@/components/app-shell";
import { TimeBar } from "@/components/time-bar";
import { Button } from "@/components/ui/button";
import { Empty, ErrorNotice, Loading, TABLE, TD, TH, TableScroll, fmtDate } from "@/components/workbench/common";

const FILL: Record<Outcome, string> = {
  right: "bg-viz-2",
  partly: "bg-viz-4",
  wrong: "bg-viz-bad",
  refused: "bg-viz-rest",
  ungraded: "border border-dashed border-muted",
};
const focus = "rounded focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-500";

function AnswerBar({ name, counts, runId }: { name: string; counts: AnswerCounts; runId: string }) {
  const parts = outcomes(counts);
  // One or two missing grades are failures of the judge; many mean that it is still at work.
  const unfinished = counts.ungraded > counts.answerable / 10;
  return (
    <div>
      <h3>
        <Link href={runHref(runId)} className={cn("hover:underline", focus)}>
          <span className="text-2xl font-semibold tabular-nums">
            {unfinished ? counts.right : `${counts.right} of ${counts.answerable}`}
          </span>{" "}
          right on the {name}
          {unfinished && ", grading is not finished"}
        </Link>
      </h3>
      <div aria-hidden="true" className="mt-2 flex h-6 gap-0.5">
        {parts.map((o) => (
          <div
            key={o.key}
            title={`${o.n} ${o.label}`}
            className={cn("rounded", FILL[o.key])}
            style={{ flexGrow: o.n, flexBasis: 0 }}
          />
        ))}
      </div>
      <ul className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-sm">
        {parts.map((o) => (
          <li key={o.key} className="flex items-center gap-1.5">
            <span aria-hidden="true" className={cn("h-2.5 w-2.5 rounded-sm", FILL[o.key])} />
            <span className="font-medium tabular-nums">{o.n}</span>
            <span className="text-muted">{o.label}</span>
          </li>
        ))}
      </ul>
      {counts.unanswerable > 0 && (
        <p className="mt-2 text-sm text-muted">
          {counts.correctly_refused} of {counts.unanswerable} questions that the documents do not answer were
          declined instead of made up.
        </p>
      )}
    </div>
  );
}

const VERDICT = {
  better: { icon: ArrowUp, label: "clearly better" },
  worse: { icon: ArrowDown, label: "clearly worse" },
  unclear: { icon: Equal, label: "too close to call" },
} as const;

function SetupBar({ s, budget }: { s: Setup | null; budget: number }) {
  if (!s) return <p className="text-sm text-muted">Not tested</p>;
  const v = s.versus;
  const V = v && VERDICT[v.verdict];
  return (
    <div>
      <div className="flex items-center gap-2" title={`${pct(s.mean)} over ${s.n} questions`}>
        <div
          className={cn("h-4 rounded-r", s.baseline ? "bg-viz" : "bg-viz-4")}
          style={{ width: `calc((100% - 3.5rem) * ${s.mean})` }}
        />
        <span className="font-medium tabular-nums">{pct(s.mean)}</span>
      </div>
      <p className="mt-0.5 text-sm text-muted">
        {V && v ? (
          <Link
            href={`/workbench/compare?a=${v.baseline_run_id}&b=${s.run_id}&budget=${budget}`}
            className={cn("inline-flex items-center gap-1 hover:underline", focus)}
            title={`${points(v.mean_diff)} points, likely between ${points(v.low)} and ${points(v.high)}`}
          >
            <V.icon className="h-3.5 w-3.5" aria-hidden="true" /> {V.label}
          </Link>
        ) : s.baseline ? (
          "the one to beat"
        ) : (
          "cannot be compared"
        )}
      </p>
    </div>
  );
}

function SearchChart({ sum, rows, stale }: { sum: EvaluationSummary; rows: SetupRow[]; stale: boolean }) {
  const columns = { "--sets": sum.test_sets.length } as React.CSSProperties;
  const grid = "grid gap-x-8 gap-y-3 md:grid-cols-[13rem_repeat(var(--sets),minmax(0,1fr))]";
  return (
    <div className={cn("transition-opacity", stale && "opacity-50")} style={columns}>
      <div aria-hidden="true" className={cn(grid, "border-b border-line pb-2 text-sm font-medium max-md:hidden")}>
        <span />
        {sum.test_sets.map((t) => (
          <span key={testSetKey(t)}>{datasetName(t)}</span>
        ))}
      </div>
      <ul>
        {rows.map((r) => (
          <li key={r.key} className={cn(grid, "border-b border-line py-3")}>
            <div>
              <p className="font-medium">{r.name}</p>
              <p className="text-sm text-muted">
                {r.term}
                {r.baseline && ", used in the app"}
              </p>
            </div>
            {r.cells.map((c, i) => (
              <div key={testSetKey(sum.test_sets[i])}>
                <p className="mb-1 text-sm text-muted md:sr-only">{datasetName(sum.test_sets[i])}</p>
                <SetupBar s={c} budget={sum.budget} />
              </div>
            ))}
          </li>
        ))}
      </ul>
    </div>
  );
}

function AllRuns() {
  const q = useInfiniteQuery({
    queryKey: ["wb", "runs", "pages"],
    queryFn: ({ pageParam }) => listRuns(pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
  });
  const runs = q.data?.pages.flatMap((p) => p.items) ?? [];
  return (
    <div className="mt-3">
      {q.isPending && <Loading what="runs" />}
      {q.isError && <ErrorNotice error={q.error} />}
      {runs.length > 0 && (
        <TableScroll label="All test runs">
          <table className={TABLE}>
            <thead>
              <tr>
                {["Started", "Test set", "Setup", "Tested", "Questions", "Status"].map((h) => (
                  <th key={h} className={TH}>
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {runs.map((r) => (
                <tr key={r.id}>
                  <td className={TD}>
                    <Link className="underline" href={runHref(r.id)}>
                      {fmtDate(r.created_at)}
                    </Link>
                  </td>
                  <td className={TD}>{datasetName(r)}</td>
                  <td className={TD}>{r.config.name ?? r.config.hash.slice(0, 8)}</td>
                  <td className={TD}>{r.mode === "answer" ? "answers" : "search"}</td>
                  <td className={TD}>
                    {r.counts.done}/{r.counts.total}
                  </td>
                  <td className={TD}>{r.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableScroll>
      )}
      {q.hasNextPage && (
        <Button className="mt-3" variant="outline" size="sm" disabled={q.isFetchingNextPage} onClick={() => void q.fetchNextPage()}>
          {q.isFetchingNextPage ? "Loading..." : "Load more"}
        </Button>
      )}
    </div>
  );
}

const graded = (t: TestSet) => (t.answers?.counts ? { set: t, counts: t.answers.counts, runId: t.answers.run_id } : null);

function Dashboard({ sum, stale, budget, onBudget }: { sum: EvaluationSummary; stale: boolean; budget: number; onBudget: (b: number) => void }) {
  const [showRuns, setShowRuns] = useState(false);
  const answers = sum.test_sets.map(graded).filter((a) => a !== null);
  const rows = setupRows(sum);
  const timed = sum.test_sets.filter((t) => t.answers?.times);
  const h2 = "text-lg font-semibold";
  return (
    <div className="space-y-12">
      {answers.length > 0 && (
        <section aria-labelledby="answers">
          <h2 id="answers" className={h2}>Are the answers right?</h2>
          <p className="mt-1 mb-5 max-w-2xl text-sm text-muted">
            The app answered questions whose correct answers are known. Another AI model graded them,
            and no person has checked the grades yet.
          </p>
          <div className="grid gap-x-10 gap-y-8 md:grid-cols-2">
            {answers.map((a) => (
              <AnswerBar key={testSetKey(a.set)} name={datasetName(a.set)} counts={a.counts} runId={a.runId} />
            ))}
          </div>
        </section>
      )}

      {rows.length > 0 && (
        <section aria-labelledby="search">
          <h2 id="search" className={h2}>Which search finds the right text?</h2>
          <p className="mt-1 max-w-2xl text-sm text-muted">
            The share of the needed text that each kind of search found. Each one is compared with the
            search the app uses.
          </p>
          <fieldset className="my-4 flex flex-wrap items-center gap-2 text-sm">
            <legend className="float-left mr-2">Text the model may read</legend>
            <div className="flex rounded-lg border border-line p-0.5">
              {BUDGETS.map((b) => (
                <label
                  key={b}
                  className="cursor-pointer rounded-md px-3 py-1 tabular-nums has-checked:bg-foreground has-checked:text-background has-focus-visible:outline-2 has-focus-visible:outline-offset-1 has-focus-visible:outline-neutral-500"
                >
                  <input type="radio" name="budget" className="sr-only" checked={budget === b} onChange={() => onBudget(b)} />
                  {b.toLocaleString("en")}
                </label>
              ))}
            </div>
            <span className="text-muted">tokens</span>
          </fieldset>
          <SearchChart sum={sum} rows={rows} stale={stale} />
        </section>
      )}

      {timed.length > 0 && (
        <section aria-labelledby="time">
          <h2 id="time" className={h2}>Where does the time go?</h2>
          <p className="mt-1 mb-5 max-w-2xl text-sm text-muted">
            The typical time of each step for one answer, measured on the computer that ran the test.
          </p>
          <div className="grid gap-x-10 gap-y-8 md:grid-cols-2">
            {timed.map((t) => {
              const s = t.answers!.times!;
              return (
                <div key={testSetKey(t)}>
                  <h3 className="mb-2 font-medium">{datasetName(t)}</h3>
                  <TimeBar
                    parts={[
                      { label: "searching", ms: s.search_ms },
                      { label: "reading the passages", ms: s.first_word_ms },
                      { label: "writing", ms: s.writing_ms },
                      { label: "checking", ms: s.check_ms },
                    ]}
                  />
                </div>
              );
            })}
          </div>
        </section>
      )}

      <details onToggle={(e) => setShowRuns(e.currentTarget.open)}>
        <summary className={cn("w-fit cursor-pointer font-medium", focus)}>All test runs</summary>
        {showRuns && <AllRuns />}
      </details>
    </div>
  );
}

/** Everything the tests measured, on one page (ADR-0057). */
export function ResultsPage() {
  const [budget, setBudget] = useState<number>(1000);
  const q = useQuery({
    queryKey: ["wb", "summary", budget],
    queryFn: () => getEvaluationSummary(budget),
    placeholderData: keepPreviousData,
  });
  return (
    <AppShell title="Test results">
      <div className="min-w-0 flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-5xl px-4 pt-4 pb-12">
          {q.isPending && <Loading what="test results" />}
          {q.isError && <ErrorNotice error={q.error} />}
          {q.data?.test_sets.length === 0 && (
            <Empty>No tests have been run yet. They are started from the command line.</Empty>
          )}
          {q.data && q.data.test_sets.length > 0 && (
            <Dashboard sum={q.data} stale={q.isPlaceholderData} budget={budget} onBudget={setBudget} />
          )}
        </div>
      </div>
    </AppShell>
  );
}
