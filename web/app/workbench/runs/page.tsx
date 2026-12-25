"use client";

import { useInfiniteQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Empty, ErrorNotice, Loading, Page, TABLE, TD, TableScroll, TH, fmtDate, fmtMetric, metricLabel } from "@/components/workbench/common";
import { listRuns } from "@/lib/workbench-api";

const HEADLINE = ["recall_at_budget", "hit_at_budget", "mrr_at_k", "budget_fill"];

export default function RunsPage() {
  const q = useInfiniteQuery({
    queryKey: ["wb", "runs", "pages"],
    queryFn: ({ pageParam }) => listRuns(pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
  });
  const runs = q.data?.pages.flatMap((p) => p.items) ?? [];
  const [picked, setPicked] = useState<string[]>([]);
  const toggle = (id: string) =>
    setPicked((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p, id].slice(-2)));
  return (
    <Page current="/workbench/runs" title="Runs">
      {q.isPending && <Loading what="runs" />}
      {q.isError && <ErrorNotice error={q.error} />}
      {q.data && runs.length === 0 && <Empty>No runs yet. Start one from the CLI.</Empty>}
      {q.data && runs.length > 0 && (
        <>
          <div className="mb-3 flex items-center gap-3 text-sm">
            <span className="text-muted">Select two runs to compare. The first one you select is A.</span>
            {picked.length === 2 ? (
              <Button asChild size="sm">
                <Link href={`/workbench/compare?a=${picked[0]}&b=${picked[1]}`}>Compare</Link>
              </Button>
            ) : (
              <Button size="sm" disabled>
                Compare
              </Button>
            )}
          </div>
          <TableScroll label="Runs">
            <table className={TABLE}>
              <thead>
                <tr>
                  <th className={TH}>
                    <span className="sr-only">Compare</span>
                  </th>
                  {["Created", "Collection", "Config", "Split", "Status", "Counts", ...HEADLINE].map((h) => (
                    <th key={h} className={TH}>
                      {metricLabel(h)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {runs.map((r) => (
                  <tr key={r.id}>
                    <td className={TD}>
                      <input
                        type="checkbox"
                        aria-label={`Select run ${r.id}`}
                        checked={picked.includes(r.id)}
                        onChange={() => toggle(r.id)}
                      />
                    </td>
                    <td className={TD}>
                      <Link className="whitespace-nowrap underline" href={`/workbench/runs/${r.id}`}>
                        {fmtDate(r.created_at)}
                      </Link>
                    </td>
                    <td className={TD}>{r.collection.name}</td>
                    <td className={TD}>
                      {r.config.name ?? r.config.hash.slice(0, 8)} ({r.config.retriever ?? "?"})
                    </td>
                    <td className={TD}>{r.split}</td>
                    <td className={TD}>{r.status}</td>
                    <td className={TD}>
                      {r.counts.done}/{r.counts.total}
                      {r.counts.failed > 0 && `, ${r.counts.failed} failed`}
                    </td>
                    {HEADLINE.map((n) => (
                      <td key={n} className={TD}>
                        {fmtMetric(r.metrics.find((m) => m.name === n))}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </TableScroll>
          {q.isFetchNextPageError && <ErrorNotice error={q.error} />}
          {q.hasNextPage && (
            <Button className="mt-3" variant="outline" size="sm" onClick={() => q.fetchNextPage()} disabled={q.isFetchingNextPage}>
              {q.isFetchingNextPage ? "Loading..." : "Load more"}
            </Button>
          )}
        </>
      )}
    </Page>
  );
}
