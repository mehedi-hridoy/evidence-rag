// @vitest-environment jsdom
import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { AnswerBlockView } from "./answer-block-view";
import { IntervalBar, VerdictBadge, verdictLabel } from "./common";
import { CompareView, SplitsSection } from "./compare-view";
import { AnswerSplitsView, SplitsView } from "./splits-view";
import { TraceDetail, orderStages } from "./trace-view";
import comparison from "@/lib/fixtures/workbench/comparison.json";
import splitsFixture from "@/lib/fixtures/workbench/compare-splits.json";
import traceChat from "@/lib/fixtures/workbench/trace-chat.json";
import traceEval from "@/lib/fixtures/workbench/trace-eval.json";
import type { AnswerReport, AnswerSplits, CompareSplits, Comparison, TraceView } from "@/lib/workbench-api";

afterEach(cleanup);

describe("verdict", () => {
  it("maps every verdict to a text label", () => {
    expect(verdictLabel("b_better")).toBe("B is better");
    expect(verdictLabel("a_better")).toBe("A is better");
    expect(verdictLabel("no_detectable_difference")).toBe("No detectable difference");
    render(<VerdictBadge verdict="a_better" />);
    expect(screen.getByText("A is better")).toBeTruthy();
  });
});

describe("IntervalBar", () => {
  it("places the zero line inside the range when the interval spans zero", () => {
    render(<IntervalBar low={-0.1} high={0.1} mean={0} confidence={0.95} />);
    const bar = screen.getByTestId("interval-bar");
    expect(bar.getAttribute("data-spans-zero")).toBe("true");
    expect(screen.getByTestId("interval-zero").style.left).toBe("50%");
    expect(screen.getByTestId("interval-range").style.left).toBe("10%");
    expect(screen.getByTestId("interval-range").style.width).toBe("80%");
  });
  it("keeps the range right of zero when low > 0", () => {
    render(<IntervalBar low={0.02} high={0.1} mean={0.06} confidence={0.95} />);
    expect(screen.getByTestId("interval-bar").getAttribute("data-spans-zero")).toBe("false");
    const zero = parseFloat(screen.getByTestId("interval-zero").style.left);
    expect(parseFloat(screen.getByTestId("interval-range").style.left)).toBeGreaterThan(zero);
  });
});

describe("CompareView", () => {
  const data = comparison as unknown as Comparison;
  it("shows verdict text, McNemar and keeps question order as given", () => {
    render(<CompareView data={data} />);
    expect(screen.getByText("No detectable difference")).toBeTruthy();
    expect(screen.getByText(/spans zero/)).toBeTruthy();
    expect(screen.getByText(/p = 0\.625/)).toBeTruthy();
    expect(screen.getByText(/Wins 5 \/ losses 2 \/ ties 27/)).toBeTruthy();
    const rows = screen.getAllByRole("row").slice(1);
    expect(rows[0].textContent).toContain("fa-003");
    expect(rows[1].textContent).toContain("fa-017");
  });
  it("does not recompute: reversed input stays reversed", () => {
    render(<CompareView data={{ ...data, questions: [...data.questions].reverse() }} />);
    expect(screen.getAllByRole("row")[1].textContent).toContain("fa-017");
  });
});

describe("Compare splits", () => {
  const splits = splitsFixture as unknown as CompareSplits;
  const base = comparison as unknown as Comparison;
  it("labels the section exploratory and renders compared cells", () => {
    render(<CompareView data={{ ...base, splits }} />);
    const sec = screen.getByTestId("compare-splits");
    expect(within(sec).getByText("Exploratory, uncorrected per-cell comparisons")).toBeTruthy();
    const row = within(sec).getByText("en -> en").closest("tr") as HTMLElement;
    expect(row.textContent).toContain("12");
    expect(row.textContent).toContain("B is better");
    expect(row.textContent).toContain("[1.000, 1.000]");
    expect(row.textContent).toContain("1.000");
  });
  it("shows skipped cells with the reason and no verdict", () => {
    render(<SplitsSection splits={splits} />);
    const row = screen.getByText("bn -> bn").closest("tr") as HTMLElement;
    expect(row.getAttribute("data-status")).toBe("skipped");
    expect(row.textContent).toContain("skipped (too few questions)");
    expect(within(row).queryByText(/better|No detectable/)).toBeNull();
  });
  it("names the difference column after what the value is", () => {
    const view = render(<CompareView data={{ ...(comparison as unknown as Comparison), splits }} />);
    expect(screen.getAllByRole("columnheader", { name: "Diff (B - A)" }).length).toBe(4);
    view.unmount();
    render(<CompareView data={{ ...(comparison as unknown as Comparison), splits, higher_is_better: false }} />);
    expect(screen.queryByRole("columnheader", { name: "Diff (B - A)" })).toBeNull();
    expect(screen.getAllByRole("columnheader", { name: "Improvement (B vs A)" }).length).toBe(4);
    expect(screen.getByRole("heading", { name: "Improvement (B vs A)" })).toBeTruthy();
  });
  it("is hidden when splits is null or absent", () => {
    render(<CompareView data={{ ...base, splits: null }} />);
    expect(screen.queryByTestId("compare-splits")).toBeNull();
    cleanup();
    render(<CompareView data={base} />);
    expect(screen.queryByTestId("compare-splits")).toBeNull();
  });
  it("labels McNemar with its metric and shows lower-is-better caption", () => {
    render(<SplitsSection splits={splits} />);
    expect(screen.getAllByText("McNemar p (hit_at_budget)").length).toBeGreaterThan(0);
    expect(screen.queryByText(/Lower is better/)).toBeNull();
    cleanup();
    render(<SplitsSection splits={splits} higherIsBetter={false} />);
    expect(screen.getByText(/Lower is better/)).toBeTruthy();
  });
  it("renders a dash when a cell has no McNemar (non-binary metric)", () => {
    const noMc = JSON.parse(JSON.stringify(splits)) as CompareSplits;
    for (const c of [...noMc.by_register, ...noMc.by_language_pair, ...noMc.by_query_language])
      if (c.comparison) c.comparison.mcnemar = null;
    render(<SplitsSection splits={noMc} />);
    const row = screen.getByText("standard").closest("tr") as HTMLElement;
    expect(row.lastElementChild?.textContent).toBe("-");
    expect(screen.getAllByText("McNemar p").length).toBeGreaterThan(0);
  });
  it("shows the strata mismatch notice only when > 0", () => {
    render(<SplitsSection splits={splits} />);
    expect(screen.queryByRole("note")).toBeNull();
    cleanup();
    render(<SplitsSection splits={{ ...splits, strata_mismatch: 3 }} />);
    expect(screen.getByRole("note").textContent).toContain("3 paired question");
  });
});

describe("TraceDetail", () => {
  const chat = traceChat as unknown as TraceView;
  const evalT = traceEval as unknown as TraceView;
  it("orders known stages then unknown ones", () => {
    expect(orderStages({ experimental_rerank: {}, fused: {}, vector: {}, rewrite: {}, bm25: {} })).toEqual([
      "rewrite",
      "vector",
      "bm25",
      "fused",
      "experimental_rerank",
    ]);
  });
  it("renders hit tables for vector, bm25, fused and JSON for an unknown stage", () => {
    render(<TraceDetail trace={chat} onPromote={() => {}} />);
    for (const s of ["vector", "bm25", "fused"]) {
      const panel = screen.getByTestId(`stage-${s}`);
      expect(within(panel).getByRole("table")).toBeTruthy();
    }
    expect(within(screen.getByTestId("stage-vector")).getByText("path-params.md")).toBeTruthy();
    const unknown = screen.getByTestId("stage-experimental_rerank");
    expect(within(unknown).queryByRole("table")).toBeNull();
    expect(unknown.textContent).toContain("unknown stage");
  });
  it("renders the language floor stage after vector as a hit table", () => {
    const stages = {
      context: {},
      language_floor: { ...(chat.stages.vector as object), languages: ["en", "bn"] },
      vector: chat.stages.vector,
    };
    expect(orderStages(stages)).toEqual(["vector", "language_floor", "context"]);
    render(<TraceDetail trace={{ ...chat, stages }} onPromote={() => {}} />);
    const panel = screen.getByTestId("stage-language_floor");
    expect(within(panel).getByRole("table")).toBeTruthy();
    expect(within(panel).getByText("path-params.md")).toBeTruthy();
  });
  it("tells created from already-promoted", () => {
    render(<TraceDetail trace={chat} onPromote={() => {}} promoted />);
    expect(screen.getByRole("status").textContent).toBe("Golden draft created.");
    cleanup();
    render(<TraceDetail trace={chat} onPromote={() => {}} promoted alreadyPromoted />);
    expect(screen.getByRole("status").textContent).toContain("Already promoted");
  });
  it("enables promote for chat and disables it for eval traces", () => {
    render(<TraceDetail trace={chat} onPromote={() => {}} />);
    expect((screen.getByRole("button", { name: "Promote to golden draft" }) as HTMLButtonElement).disabled).toBe(false);
    cleanup();
    render(<TraceDetail trace={evalT} onPromote={() => {}} />);
    expect((screen.getByRole("button", { name: "Promote to golden draft" }) as HTMLButtonElement).disabled).toBe(true);
  });
});

const M = (name: string, mean: number | null, n: number) => ({ name, params: { budget: 2000, theta: 0.5 }, mean, n });
const ALL = (mean: number | null, n: number) =>
  ["recall_at_budget", "hit_at_budget", "mrr_at_k", "budget_fill"].map((k) => M(k, mean, n));

describe("SplitsView", () => {
  it("renders nothing for absent or null splits", () => {
    const a = render(<SplitsView splits={undefined} />);
    expect(a.container.innerHTML).toBe("");
    const b = render(<SplitsView splits={null} />);
    expect(b.container.innerHTML).toBe("");
  });
  it("shows n in each cell, a dash for empty cells and lang=bn on Bangla labels", () => {
    render(
      <SplitsView
        splits={{
          document_language_basis: "evidence",
          by_language_pair: [
            { query_language: "en", document_language: "en", n_questions: 7, metrics: ALL(0.62, 6) },
            { query_language: "bn", document_language: "en", n_questions: 0, metrics: ALL(null, 0) },
          ],
          by_register: [{ register: "dialect", n_questions: 3, metrics: ALL(null, 0) }],
          by_query_language: [{ language: "bn", n_questions: 3, metrics: ALL(0.5, 3) }],
        }}
      />,
    );
    const pair = screen.getByTestId("split-By question and evidence language");
    const rows = within(pair).getAllByRole("row");
    expect(within(rows[1]).getAllByRole("cell")[1].textContent).toBe("0.620 (n=6)");
    expect(within(rows[2]).getAllByRole("cell")[1].textContent).toBe("-");
    expect(within(screen.getByTestId("split-By register")).getAllByRole("cell")[1].textContent).toBe("- (n=0)");
    expect(document.querySelectorAll('span[lang="bn"]').length).toBe(2);
    expect(within(pair).getAllByRole("rowheader")[0].textContent).toBe("English (en) / English (en)");
  });
  it("does not render other as other (other)", () => {
    render(<SplitsView splits={{ document_language_basis: "evidence", by_language_pair: [{ query_language: "en", document_language: "other", n_questions: 1, metrics: ALL(0.1, 1) }], by_register: [], by_query_language: [] }} />);
    expect(screen.getByRole("rowheader").textContent).toBe("English (en) / other");
  });
});

describe("AnswerSplitsView", () => {
  const verdicts = (claims: number, share: number | null) => ({
    n_questions: claims ? 2 : 0,
    claims_total: claims,
    supported: claims / 2,
    misattributed: 0,
    unsupported: claims / 2,
    uncited: 0,
    micro: { supported: share, misattributed: claims ? 0 : null, unsupported: share, uncited: claims ? 0 : null },
    macro_supported_share: { mean: share, n: claims ? 2 : 0 },
  });
  const splits: AnswerSplits = {
    by_query_language: [
      {
        language: "bn",
        n_questions: 4,
        n_items: 3,
        abstention: { n_unanswerable: 1, n_answerable: 2, tp: 1, fp: 0, fn: 0, n_abstained: 1, precision: 1, recall: 1 },
        verdicts: verdicts(4, 0.5),
        verify_parse_error: { rate: 0, n: 2 },
      },
    ],
    by_register: [
      {
        register: "dialect",
        n_questions: 0,
        n_items: 0,
        abstention: { n_unanswerable: 0, n_answerable: 0, tp: 0, fp: 0, fn: 0, n_abstained: 0, precision: null, recall: null },
        verdicts: verdicts(0, null),
        verify_parse_error: { rate: null, n: 0 },
      },
    ],
    unlabelled_query_language: 2,
    unlabelled_register: 0,
  };
  const cells = (title: string) =>
    within(screen.getByTestId(`answer-split-${title}`))
      .getAllByRole("cell")
      .map((c) => c.textContent);

  it("renders nothing for retrieval runs", () => {
    expect(render(<AnswerSplitsView splits={undefined} />).container.innerHTML).toBe("");
    expect(render(<AnswerSplitsView splits={null} />).container.innerHTML).toBe("");
  });
  it("shows n beside every value, dashes for empty cells and the unlabelled count", () => {
    render(<AnswerSplitsView splits={splits} />);
    expect(cells("By question language")).toEqual([
      "4", "3", "1.000 (n=1)", "1.000 (n=1)", "0.500 (n=4)", "0.000 (n=4)",
      "0.500 (n=4)", "0.000 (n=4)", "0.500 (n=2)", "0.000 (n=2)",
    ]);
    expect(cells("By register")).toEqual(["0", "0", "-", "-", "-", "-", "-", "-", "-", "-"]);
    expect(screen.getByRole("note").textContent).toContain("2 question(s) have no label");
  });
  it("shows a null value as a dash with its n, never 0", () => {
    const [cell] = splits.by_query_language;
    render(
      <AnswerSplitsView
        splits={{ ...splits, by_query_language: [{ ...cell, abstention: { ...cell.abstention, recall: null, n_unanswerable: 0 } }] }}
      />,
    );
    expect(cells("By question language")[3]).toBe("- (n=0)");
  });
});

describe("AnswerBlockView", () => {
  const answer: AnswerReport = {
    metric_version: 1,
    n_items: 9,
    abstention: { n_unanswerable: 4, n_answerable: 5, tp: 2, fp: 1, fn: 2, n_abstained: 3, precision: 2 / 3, recall: 0.5 },
    verdicts: {
      n_questions: 6,
      claims_total: 10,
      supported: 7,
      misattributed: 1,
      unsupported: 2,
      uncited: 0,
      micro: { supported: 0.7, misattributed: 0.1, unsupported: 0.2, uncited: 0 },
      macro_supported_share: { mean: 0.75, n: 4 },
    },
    verify_parse_error: { rate: 0.125, n: 8 },
    length_count: 1,
    citations: { total: 12, unresolved: 3 },
    splits: null,
  };
  const cells = (caption: string) =>
    within(screen.getByTestId(`answer-${caption}`))
      .getAllByRole("cell")
      .map((c) => c.textContent);

  it("shows every figure of an answer run with its n", () => {
    render(<AnswerBlockView answer={answer} />);
    expect(screen.getByText("Done questions: 9")).toBeTruthy();
    expect(cells("Abstention")).toEqual(["0.667 (n=3)", "0.500 (n=4)", "2", "1", "2"]);
    expect(cells("Claim verdicts")).toEqual([
      "7", "0.700 (n=10)", "1", "0.100 (n=10)", "2", "0.200 (n=10)", "0", "0.000 (n=10)",
    ]);
    expect(cells("Other")).toEqual(["10", "6", "0.750 (n=4)", "0.125 (n=8)", "1", "12", "3"]);
  });
  it("shows null rates as a dash, never 0", () => {
    const none = { supported: null, misattributed: null, unsupported: null, uncited: null };
    render(
      <AnswerBlockView
        answer={{
          ...answer,
          abstention: { ...answer.abstention, precision: null, recall: null, n_abstained: 0, n_unanswerable: 0 },
          verdicts: { ...answer.verdicts, claims_total: 0, micro: none, macro_supported_share: { mean: null, n: 0 } },
          verify_parse_error: { rate: null, n: 0 },
        }}
      />,
    );
    expect(cells("Abstention").slice(0, 2)).toEqual(["- (n=0)", "- (n=0)"]);
    expect(cells("Claim verdicts").filter((_, i) => i % 2 === 1)).toEqual(Array(4).fill("- (n=0)"));
    expect(cells("Other").slice(2, 4)).toEqual(["- (n=0)", "- (n=0)"]);
  });
  it("renders nothing for retrieval runs", () => {
    expect(render(<AnswerBlockView answer={null} />).container.innerHTML).toBe("");
    expect(render(<AnswerBlockView answer={undefined} />).container.innerHTML).toBe("");
  });
});
