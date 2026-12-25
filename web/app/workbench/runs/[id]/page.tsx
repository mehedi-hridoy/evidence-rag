"use client";

import { keepPreviousData, useInfiniteQuery, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { AnswerBlockView } from "@/components/workbench/answer-block-view";
import { COLS, Empty, ErrorNotice, Loading, Page, TABLE, TableScroll, TD, TH, fmt, fmtMetric, metricLabel, SELECT } from "@/components/workbench/common";
import { AnswerSplitsView, SplitsView } from "@/components/workbench/splits-view";
import { BUDGETS, THETAS, getRun, getRunItems } from "@/lib/workbench-api";

export default function RunDetailPage() {
  const { id } = useParams<{ id: string }>();
  const [budget, setBudget] = useState<number>(2000);
  const [theta, setTheta] = useState<number>(0.5);
  const run = useQuery({ queryKey: ["wb", "run", id, budget, theta], queryFn: () => getRun(id, { budget, theta }),
    placeholderData: keepPreviousData,
  });
  const items = useInfiniteQuery({
    queryKey: ["wb", "items", id, budget, theta],
    queryFn: ({ pageParam }) => getRunItems(id, { budget, theta }, pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
    placeholderData: keepPreviousData,
  });
  const rows = items.data?.pages.flatMap((p) => p.items) ?? [];
  const d = run.data;
  return (
    <Page current="/workbench/runs" title="Run">
      {run.isPending && <Loading what="run" />}
      {run.isError && <ErrorNotice error={run.error} />}
      {d && (
        <div className="space-y-6">
          <section className="text-sm">
            <p>
              {d.collection.name} / {d.dataset} {d.dataset_version} ({d.split}); status {d.status}; commit{" "}
              <span title={d.git_commit ?? undefined}>{d.git_commit?.slice(0, 7)}</span>
            </p>
            <p>
              Config {d.config.name ?? d.config.hash.slice(0, 8)}; {d.counts.done}/{d.counts.total} done, {d.counts.failed}{" "}
              failed, {d.counts.pending} pending
            </p>
            <div className="mt-2 flex gap-4">
              <label>
                Budget{" "}
                <select className={SELECT} value={budget} onChange={(e) => setBudget(Number(e.target.value))}>
                  {BUDGETS.map((b) => (
                    <option key={b} value={b}>
                      {b}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Theta{" "}
                <select className={SELECT} value={theta} onChange={(e) => setTheta(Number(e.target.value))}>
                  {THETAS.map((t) => (
                    <option key={t} value={t}>
                      {t}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          </section>
          <section>
            <h2 className="mb-1 font-medium">Metrics</h2>
            <ul className="text-sm">
              {d.metrics.map((m) => (
                <li key={m.name}>
                  {metricLabel(m.name)}: {fmtMetric(m)}
                </li>
              ))}
            </ul>
          </section>
          <section>
            <h2 className="mb-1 font-medium">By question type</h2>
            {d.by_type.length === 0 ? (
              <Empty>No per-type data.</Empty>
            ) : (
              <TableScroll label="By question type">
<table className={TABLE}>
                <thead>
                  <tr>
                    {["Type", "Questions", ...COLS].map((h) => (
                      <th key={h} className={TH}>
                        {metricLabel(h)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {d.by_type.map((t) => (
                    <tr key={t.type}>
                      <td className={TD}>{t.type}</td>
                      <td className={TD}>{t.n_questions}</td>
                      {COLS.map((n) => (
                        <td key={n} className={TD}>
                          {fmtMetric(t.metrics.find((m) => m.name === n))}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
</TableScroll>
            )}
          </section>
          <AnswerBlockView answer={d.answer} />
          <SplitsView splits={d.splits} />
          <AnswerSplitsView splits={d.answer?.splits} />
          <section>
            <h2 className="mb-1 font-medium">Theta sensitivity</h2>
            <TableScroll label="Theta sensitivity">
<table className={TABLE}>
              <thead>
                <tr>
                  {["Theta", "recall_at_budget", "hit_at_budget"].map((h) => (
                    <th key={h} className={TH}>
                      {metricLabel(h)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {d.sensitivity.map((s) => (
                  <tr key={s.theta}>
                    <td className={TD}>{s.theta}</td>
                    <td className={TD}>{fmtMetric(s.recall_at_budget)}</td>
                    <td className={TD}>{fmtMetric(s.hit_at_budget)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
</TableScroll>
          </section>
          <section>
            <h2 className="mb-1 font-medium">Questions</h2>
            {items.isPending && <Loading what="questions" />}
            {items.isError && <ErrorNotice error={items.error} />}
            {items.data && rows.length === 0 && <Empty>No questions.</Empty>}
            {items.data && rows.length > 0 && (
              <TableScroll label="Questions">
<table className={TABLE}>
                <thead>
                  <tr>
                    {["Question", "Type", "Answerable", "Status", ...COLS, "Trace"].map((h) => (
                      <th key={h} className={TH}>
                        {metricLabel(h)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {rows.map((it) => (
                    <tr key={it.question_id}>
                      <td className={TD} title={it.query ?? undefined}>
                        {it.question_id}
                      </td>
                      <td className={TD}>{it.question_type}</td>
                      <td className={TD}>{it.answerable == null ? "?" : it.answerable ? "yes" : "no"}</td>
                      <td className={TD}>
                        {it.status}
                        {it.error && `: ${it.error}`}
                      </td>
                      {COLS.map((n) => (
                        <td key={n} className={TD}>
                          {fmt(it.values[n])}
                        </td>
                      ))}
                      <td className={TD}>
                        {it.trace_id ? (
                          <Link className="underline" href={`/workbench/traces/${it.trace_id}`}>
                            trace
                          </Link>
                        ) : (
                          "-"
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
</TableScroll>
            )}
            {items.hasNextPage && (
              <Button className="mt-3" variant="outline" size="sm" onClick={() => items.fetchNextPage()} disabled={items.isFetchingNextPage}>
                {items.isFetchingNextPage ? "Loading..." : "Load more"}
              </Button>
            )}
          </section>
        </div>
      )}
    </Page>
  );
}
