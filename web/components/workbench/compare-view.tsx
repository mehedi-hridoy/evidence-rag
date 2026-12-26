import Link from "next/link";
import type { CompareSplits, Comparison, RunRef } from "@/lib/workbench-api";
import { IntervalBar, TABLE, TableScroll, TD, TH, VerdictBadge, fmt, metricLabel } from "./common";

const runName = (r: RunRef) => r.config.name ?? r.config.hash.slice(0, 8);

/** For lower-is-better metrics the server's differences are sign-flipped to improvement. */
const diffLabel = (higherIsBetter: boolean) => (higherIsBetter ? "Diff (B - A)" : "Improvement (B vs A)");

type Cell = Pick<CompareSplits["by_register"][number], "n" | "status" | "reason" | "mean_a" | "mean_b" | "comparison">;

function SplitTable({
  title,
  rows,
  mcnemarMetric,
  diffHead,
}: {
  title: string;
  diffHead: string;
  rows: Array<{ label: string; cell: Cell }>;
  mcnemarMetric: string | null;
}) {
  return (
    <div>
      <h3 className="mb-1 text-sm font-medium">{title}</h3>
      <TableScroll label={title}>
<table className={TABLE}>
        <thead>
          <tr>
            {["Cell", "n", "Status", "A", "B", diffHead, "95% CI", "Verdict", mcnemarMetric ? `McNemar p (${metricLabel(mcnemarMetric)})` : "McNemar p"].map((h) => (
              <th key={h} className={TH}>
                {metricLabel(h)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map(({ label, cell }) => {
            const c = cell.comparison;
            return (
              <tr key={label} data-status={cell.status}>
                <td className={TD}>{label}</td>
                <td className={TD}>{cell.n}</td>
                <td className={TD}>
                  {cell.status === "ok" ? "ok" : `skipped (${(cell.reason ?? "").replaceAll("_", " ")})`}
                </td>
                <td className={TD}>{fmt(cell.mean_a)}</td>
                <td className={TD}>{fmt(cell.mean_b)}</td>
                <td className={TD}>{c ? fmt(c.mean_diff) : "-"}</td>
                <td className={TD}>{c ? `[${fmt(c.interval.low)}, ${fmt(c.interval.high)}]` : "-"}</td>
                <td className={TD}>{c ? <VerdictBadge verdict={c.verdict} /> : "-"}</td>
                <td className={TD}>{c?.mcnemar ? fmt(c.mcnemar.p_value) : "-"}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
</TableScroll>
    </div>
  );
}

/** Hidden when `splits` is null. Cells are exploratory and uncorrected (ADR-0044). */
export function SplitsSection({
  splits,
  higherIsBetter = true,
}: {
  splits: CompareSplits | null | undefined;
  higherIsBetter?: boolean;
}) {
  if (!splits) return null;
  const cells = [...splits.by_language_pair, ...splits.by_register, ...splits.by_query_language];
  const mcnemarMetric = cells.find((c) => c.comparison?.mcnemar)?.comparison?.mcnemar?.metric ?? null;
  return (
    <section data-testid="compare-splits" className="space-y-3">
      <h2 className="text-sm font-medium">Exploratory, uncorrected per-cell comparisons</h2>
      <p className="text-xs text-muted">
        Cells with fewer than {splits.min_n} questions are skipped. Many cells are tested without
        multiple-comparison correction, so treat verdicts as leads, not findings.
      </p>
      {!higherIsBetter && (
        <p className="text-xs text-muted">
          Lower is better for this metric: differences are shown as improvement (B vs A).
        </p>
      )}
      {splits.strata_mismatch > 0 && (
        <p role="note" className="rounded-md border border-amber-300 bg-amber-50 p-2 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-200">
          {splits.strata_mismatch} paired question(s) have different language/register labels in the
          two runs.
        </p>
      )}
      <SplitTable
        mcnemarMetric={mcnemarMetric}
        diffHead={diffLabel(higherIsBetter)}
        title="By query/document language"
        rows={splits.by_language_pair.map((c) => ({
          label: `${c.query_language} -> ${c.document_language}`,
          cell: c,
        }))}
      />
      <SplitTable
        mcnemarMetric={mcnemarMetric}
        diffHead={diffLabel(higherIsBetter)}
        title="By register"
        rows={splits.by_register.map((c) => ({ label: c.register, cell: c }))}
      />
      <SplitTable
        mcnemarMetric={mcnemarMetric}
        diffHead={diffLabel(higherIsBetter)}
        title="By query language"
        rows={splits.by_query_language.map((c) => ({ label: c.language, cell: c }))}
      />
    </section>
  );
}

/** Renders server-computed numbers only; rows stay in the order given (regressions first). */
export function CompareView({ data }: { data: Comparison }) {
  const { metric } = data;
  const params = Object.entries(metric.params)
    .map(([k, v]) => `${k}=${v}`)
    .join(", ");
  return (
    <div className="space-y-5">
      <section>
        <p className="mb-2 text-sm text-muted">
          {metricLabel(metric.name)} ({params}) over {data.n} paired questions
          {data.excluded.missing_a + data.excluded.missing_b > 0 &&
            `; excluded: ${data.excluded.missing_a} missing in A, ${data.excluded.missing_b} missing in B`}
        </p>
        <VerdictBadge verdict={data.verdict} />
      </section>
      <section className="grid gap-4 sm:grid-cols-3">
        <div>
          <h2 className="text-sm font-medium">A: {runName(data.a)}</h2>
          <p className="text-lg">{fmt(data.mean_a)}</p>
          <p className="text-xs text-muted">n={data.n}</p>
        </div>
        <div>
          <h2 className="text-sm font-medium">B: {runName(data.b)}</h2>
          <p className="text-lg">{fmt(data.mean_b)}</p>
          <p className="text-xs text-muted">n={data.n}</p>
        </div>
        <div>
          <h2 className="text-sm font-medium">
            {diffLabel(data.higher_is_better !== false)}
          </h2>
          <p className="text-lg">{fmt(data.mean_diff)}</p>
        </div>
      </section>
      <section>
        <h2 className="text-sm font-medium">Bootstrap interval</h2>
        <IntervalBar
          low={data.interval.low}
          high={data.interval.high}
          mean={data.mean_diff}
          confidence={data.interval.confidence}
        />
        <p className="text-xs text-muted">
          {data.interval.resamples} resamples, seed {data.interval.seed}
        </p>
      </section>
      <section className="text-sm">
        <p>
          Wins {data.wins} / losses {data.losses} / ties {data.ties} (B vs A)
        </p>
        {data.mcnemar ? (
          <p>
            McNemar ({metricLabel(data.mcnemar.metric)}, n={data.mcnemar.n}): A only{" "}
            {data.mcnemar.a_only}, B only {data.mcnemar.b_only}, p ={" "}
            {fmt(data.mcnemar.p_value)}
          </p>
        ) : null}
        {data.higher_is_better === false ? (
          <p>
            Lower is better for this metric: differences are shown as
            improvement (B vs A).
          </p>
        ) : null}
      </section>
      <SplitsSection splits={data.splits} higherIsBetter={data.higher_is_better !== false} />
      <section>
        <h2 className="mb-1 text-sm font-medium">
          Questions (regressions first)
        </h2>
        <TableScroll label="Questions">
<table className={TABLE}>
          <thead>
            <tr>
              {[
                "Question",
                "Type",
                "A",
                "B",
                diffLabel(data.higher_is_better !== false),
                "Hit A",
                "Hit B",
                "Traces",
              ].map((h) => (
                <th key={h} className={TH}>
                  {metricLabel(h)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data.questions.map((q) => (
              <tr key={q.question_id}>
                <td className={TD}>{q.question_id}</td>
                <td className={TD}>{q.question_type}</td>
                <td className={TD}>{fmt(q.value_a)}</td>
                <td className={TD}>{fmt(q.value_b)}</td>
                <td className={TD}>
                  {q.diff == null
                    ? "-"
                    : `${q.diff > 0 ? "+" : ""}${q.diff.toFixed(3)}`}
                </td>
                <td className={TD}>
                  {q.hit_a == null ? "-" : q.hit_a ? "yes" : "no"}
                </td>
                <td className={TD}>
                  {q.hit_b == null ? "-" : q.hit_b ? "yes" : "no"}
                </td>
                <td className={TD}>
                  {q.trace_a && (
                    <Link
                      className="underline"
                      href={`/workbench/traces/${q.trace_a}`}
                    >
                      A
                    </Link>
                  )}{" "}
                  {q.trace_b && (
                    <Link
                      className="underline"
                      href={`/workbench/traces/${q.trace_b}`}
                    >
                      B
                    </Link>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
</TableScroll>
      </section>
    </div>
  );
}
