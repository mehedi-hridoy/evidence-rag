/** Plain names for the results dashboard. Pure; every number comes from the server. */
import type { AnswerCounts, EvaluationSummary, Setup, TestSet } from "./workbench-api";

const SEARCH: Record<string, { name: string; term: string }> = {
  vector: { name: "Meaning", term: "vector" },
  bm25: { name: "Keywords", term: "BM25" },
  hybrid: { name: "Meaning and keywords", term: "hybrid, RRF" },
};

/** "Meaning, re-ordered by a second model" and the technical name beside it. */
export function setupName(s: Pick<Setup, "retriever" | "reranked" | "chunker">): { name: string; term: string } {
  const base = SEARCH[s.retriever] ?? { name: s.retriever, term: s.retriever };
  const name = [base.name];
  const term = [base.term];
  if (s.reranked) {
    name.push("re-ordered by a second model");
    term.push("reranker");
  }
  if (s.chunker === "structure") {
    name.push("documents split at headings");
    term.push("structure chunks");
  }
  return { name: name.join(", "), term: term.join(" + ") };
}

const DATASETS: Record<string, string> = {
  fastapi: "FastAPI docs",
  "bangladesh-wiki": "Bangladesh wiki",
};
export const datasetName = (t: Pick<TestSet, "dataset">) => DATASETS[t.dataset] ?? t.dataset;
export const testSetKey = (t: Pick<TestSet, "dataset" | "dataset_version" | "split">) =>
  `${t.dataset}/${t.dataset_version}/${t.split}`;

export interface SetupRow {
  key: string;
  name: string;
  term: string;
  baseline: boolean;
  /** One per test set, in the order of the summary; null where this setup was not tested. */
  cells: Array<Setup | null>;
}

/** One row per setup across all test sets, best average first. */
export function setupRows(sum: EvaluationSummary): SetupRow[] {
  const rows = new Map<string, SetupRow>();
  sum.test_sets.forEach((t, i) => {
    for (const s of t.setups) {
      const key = `${s.retriever}/${s.reranked}/${s.chunker}`;
      const row = rows.get(key) ?? {
        key,
        ...setupName(s),
        baseline: s.baseline,
        cells: sum.test_sets.map(() => null),
      };
      row.cells[i] = s;
      rows.set(key, row);
    }
  });
  const average = (r: SetupRow) => {
    const got = r.cells.filter((c) => c !== null);
    return got.reduce((n, c) => n + c.mean, 0) / got.length;
  };
  return [...rows.values()].sort((a, b) => average(b) - average(a) || a.key.localeCompare(b.key));
}

export type Outcome = "right" | "partly" | "wrong" | "refused" | "ungraded";
export const OUTCOMES: Array<{ key: Outcome; label: string }> = [
  { key: "right", label: "right" },
  { key: "partly", label: "partly right" },
  { key: "wrong", label: "wrong" },
  { key: "refused", label: "said it could not find it" },
  { key: "ungraded", label: "not graded" },
];
export const outcomes = (c: AnswerCounts) => OUTCOMES.map((o) => ({ ...o, n: c[o.key] })).filter((o) => o.n > 0);

export const pct = (v: number) => `${Math.round(v * 100)}%`;
/** A difference in percentage points with its sign, "+8" or "-17". */
export const points = (v: number) => {
  const n = Math.round(v * 100);
  return `${n > 0 ? "+" : n < 0 ? "\u2212" : ""}${Math.abs(n)}`;
};
