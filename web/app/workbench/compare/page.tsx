"use client";

import { useQuery } from "@tanstack/react-query";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { CompareView } from "@/components/workbench/compare-view";
import { Empty, ErrorNotice, Loading, Page, metricLabel, SELECT } from "@/components/workbench/common";
import { BUDGETS, THETAS, getComparison } from "@/lib/workbench-api";

const METRICS = ["recall_at_budget", "hit_at_budget", "mrr_at_k", "budget_fill"];

function CompareInner() {
  const sp = useSearchParams();
  const router = useRouter();
  const a = sp.get("a") ?? "";
  const b = sp.get("b") ?? "";
  const metric = sp.get("metric") ?? "recall_at_budget";
  const budget = Number(sp.get("budget") ?? 2000);
  const theta = Number(sp.get("theta") ?? 0.5);
  const set = (k: string, v: string) => {
    const n = new URLSearchParams(sp.toString());
    n.set(k, v);
    router.replace(`/workbench/compare?${n}`);
  };
  const ready = Boolean(a && b);
  const cmp = useQuery({
    queryKey: ["wb", "compare", a, b, metric, budget, theta],
    queryFn: () => getComparison(a, b, { metric, budget, theta }),
    enabled: ready,
  });
  return (
    <Page title="Compare two test runs">
      <div className="mb-4 flex flex-wrap gap-4">
        <label className="text-sm">
          Metric{" "}
          <select className={SELECT} value={metric} onChange={(e) => set("metric", e.target.value)}>
            {METRICS.map((m) => (
              <option key={m} value={m}>
                {metricLabel(m)}
              </option>
            ))}
          </select>
        </label>
        <label className="text-sm">
          Budget{" "}
          <select className={SELECT} value={budget} onChange={(e) => set("budget", e.target.value)}>
            {BUDGETS.map((m) => (
              <option key={m}>{m}</option>
            ))}
          </select>
        </label>
        <label className="text-sm">
          Theta{" "}
          <select className={SELECT} value={theta} onChange={(e) => set("theta", e.target.value)}>
            {THETAS.map((m) => (
              <option key={m}>{m}</option>
            ))}
          </select>
        </label>
      </div>
      {!ready && <Empty>Pick a comparison on the test results page.</Empty>}
      {ready && cmp.isPending && <Loading what="comparison" />}
      {cmp.isError && <ErrorNotice error={cmp.error} />}
      {cmp.data && <CompareView data={cmp.data} />}
    </Page>
  );
}

export default function ComparePage() {
  return (
    <Suspense fallback={<Loading what="comparison" />}>
      <CompareInner />
    </Suspense>
  );
}
