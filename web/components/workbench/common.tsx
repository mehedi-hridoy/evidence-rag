import Link from "next/link";
import type { ReactNode } from "react";
import { ApiError, type Metric, type Verdict } from "@/lib/workbench-api";

export function WorkbenchNav({ current }: { current: string }) {
  const items = [
    ["/workbench/runs", "Runs"],
    ["/workbench/compare", "Compare"],
    ["/workbench/configs", "Configs"],
  ];
  return (
    <nav className="mb-6 flex items-center gap-4 text-sm" aria-label="Workbench">
      <Link href="/" className="text-neutral-500 underline">
        Chat
      </Link>
      {items.map(([href, label]) => (
        <Link
          key={href}
          href={href}
          aria-current={current === href ? "page" : undefined}
          className={current === href ? "font-semibold" : "text-neutral-500 hover:underline"}
        >
          {label}
        </Link>
      ))}
    </nav>
  );
}

export function Page({ current, title, children }: { current: string; title: string; children: ReactNode }) {
  return (
    <main className="mx-auto w-full max-w-6xl p-6">
      <WorkbenchNav current={current} />
      <h1 className="mb-4 text-xl font-semibold">{title}</h1>
      {children}
    </main>
  );
}

export function ErrorNotice({ error }: { error: unknown }) {
  const e = error instanceof ApiError ? error : null;
  return (
    <div role="alert" className="rounded-md border border-red-300 bg-red-50 p-3 text-sm text-red-800 dark:border-red-800 dark:bg-red-950 dark:text-red-200">
      <strong>Error{e ? ` (${e.code})` : ""}:</strong> {e ? e.message || "Request failed" : "Something went wrong"}
    </div>
  );
}

export const Loading = ({ what }: { what: string }) => (
  <p role="status" className="text-sm text-neutral-500">
    Loading {what}...
  </p>
);
export const Empty = ({ children }: { children: ReactNode }) => (
  <p className="rounded-md border border-dashed border-neutral-300 p-6 text-center text-sm text-neutral-500 dark:border-neutral-700">
    {children}
  </p>
);

export const TABLE = "w-full border-collapse text-left text-sm";
export const TH = "border-b border-neutral-300 px-2 py-1.5 font-medium dark:border-neutral-700";
export const TD = "border-b border-neutral-200 px-2 py-1.5 align-top dark:border-neutral-800";

export const fmt = (v: number | null | undefined, digits = 3) =>
  v == null ? "-" : v.toFixed(digits);
export const COLS = ["recall_at_budget", "hit_at_budget", "mrr_at_k", "budget_fill"];
export const fmtMetric = (m: Pick<Metric, "mean" | "n"> | undefined) =>
  m ? (m.mean == null ? `- (n=${m.n})` : `${m.mean.toFixed(3)} (n=${m.n})`) : "-";
const DATE = new Intl.DateTimeFormat("en-CA", {
  dateStyle: "short",
  timeStyle: "short",
  hour12: false,
  timeZone: "UTC",
});
export const fmtDate = (iso: string) => {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : `${DATE.format(d)} UTC`;
};

const VERDICTS: Record<Verdict, { label: string; cls: string }> = {
  b_better: {
    label: "B is better",
    cls: "border-green-600 bg-green-50 text-green-900 dark:bg-green-950 dark:text-green-200",
  },
  a_better: {
    label: "A is better",
    cls: "border-amber-600 bg-amber-50 text-amber-900 dark:bg-amber-950 dark:text-amber-200",
  },
  no_detectable_difference: {
    label: "No detectable difference",
    cls: "border-neutral-500 bg-neutral-100 text-neutral-800 dark:bg-neutral-800 dark:text-neutral-200",
  },
};
export const verdictLabel = (v: Verdict) => VERDICTS[v]?.label ?? String(v);

/** Text label plus colour; never colour alone. */
export function VerdictBadge({ verdict }: { verdict: Verdict }) {
  const v = VERDICTS[verdict];
  return (
    <span
      data-verdict={verdict}
      className={`inline-block rounded border px-2 py-0.5 text-sm font-semibold ${v?.cls ?? ""}`}
    >
      {verdictLabel(verdict)}
    </span>
  );
}

/** Confidence interval drawn on a zero axis, with the numbers written out beside it. */
export function IntervalBar({
  low,
  high,
  mean,
  confidence,
}: {
  low: number;
  high: number;
  mean: number;
  confidence: number;
}) {
  const extent = Math.max(Math.abs(low), Math.abs(high), Math.abs(mean), 1e-9) * 1.25;
  const pct = (x: number) => ((x + extent) / (2 * extent)) * 100;
  const spans = low <= 0 && high >= 0;
  return (
    <figure className="my-2">
      <div
        data-testid="interval-bar"
        data-spans-zero={spans}
        role="img"
        aria-label={`${Math.round(confidence * 100)}% interval ${low.toFixed(3)} to ${high.toFixed(3)}, mean ${mean.toFixed(3)}${spans ? ", includes zero" : ""}`}
        className="relative h-6 rounded bg-neutral-100 dark:bg-neutral-800"
      >
        <div
          data-testid="interval-range"
          className="absolute top-1.5 h-3 rounded bg-neutral-500"
          style={{ left: `${pct(low)}%`, width: `${Math.max(pct(high) - pct(low), 0.5)}%` }}
        />
        <div
          data-testid="interval-mean"
          className="absolute top-0.5 h-5 w-0.5 bg-neutral-900 dark:bg-neutral-100"
          style={{ left: `${pct(mean)}%` }}
        />
        <div
          data-testid="interval-zero"
          className="absolute top-0 h-6 border-l-2 border-dashed border-red-600"
          style={{ left: `${pct(0)}%` }}
        />
      </div>
      <figcaption className="mt-1 flex justify-between text-xs text-neutral-500">
        <span>{(-extent).toFixed(2)}</span>
        <span>0 (no difference)</span>
        <span>{extent.toFixed(2)}</span>
      </figcaption>
      <p className="text-sm">
        mean diff {mean.toFixed(3)}; {Math.round(confidence * 100)}% interval [{low.toFixed(3)},{" "}
        {high.toFixed(3)}]{spans ? " (spans zero)" : ""}
      </p>
    </figure>
  );
}

/** Claim verdict labels in display order. */
export const CLAIM_VERDICTS = ["supported", "misattributed", "unsupported", "uncited"] as const;

/** A server-computed rate with its own denominator. */
export const rate = (mean: number | null | undefined, n: number) => fmtMetric({ mean: mean ?? null, n });
