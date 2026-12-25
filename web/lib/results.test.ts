import { describe, expect, it } from "vitest";
import { outcomes, pct, points, setupName, setupRows } from "./results";
import type { EvaluationSummary, Setup } from "./workbench-api";

const setup = (retriever: string, mean: number, over: Partial<Setup> = {}): Setup => ({
  run_id: `${retriever}-${mean}`, created_at: "", retriever, reranked: false, chunker: "fixed", baseline: retriever === "vector",
  mean, n: 10, versus: null, ...over,
});
const set = (dataset: string, setups: Setup[]) => ({ dataset, dataset_version: "v1", split: "dev", setups, answers: null });

describe("setupRows", () => {
  const sum: EvaluationSummary = {
    budget: 1000, theta: 0.5,
    test_sets: [
      set("a", [setup("vector", 0.6), setup("bm25", 0.4)]),
      set("b", [setup("vector", 0.8), setup("hybrid", 0.9), setup("bm25", 0.7)]),
    ],
  };
  it("lines the test sets up, best average first, with gaps where nothing was tested", () => {
    const rows = setupRows(sum);
    expect(rows.map((r) => r.term)).toEqual(["hybrid, RRF", "vector", "BM25"]);
    expect(rows[0].cells.map((c) => c?.mean ?? null)).toEqual([null, 0.9]);
    expect(rows[1].baseline).toBe(true);
  });
});

it("names a setup in plain words and in technical ones", () => {
  expect(setupName(setup("vector", 1, { reranked: true, chunker: "structure" }))).toEqual({
    name: "Meaning, re-ordered by a second model, documents split at headings",
    term: "vector + reranker + structure chunks",
  });
  expect(setupName(setup("new-one", 1)).name).toBe("new-one");
});

it("formats shares and signed differences", () => {
  expect([pct(0.616), points(0.081), points(-0.17), points(0.001)]).toEqual(["62%", "+8", "\u221217", "0"]);
});

it("leaves out empty outcomes", () => {
  const counts = { judge_model: "j", answerable: 3, right: 2, partly: 0, wrong: 0, refused: 1, ungraded: 0, unanswerable: 0, correctly_refused: 0 };
  expect(outcomes(counts).map((o) => [o.key, o.n])).toEqual([["right", 2], ["refused", 1]]);
});
