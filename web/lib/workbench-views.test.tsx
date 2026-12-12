// @vitest-environment jsdom
import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { IntervalBar, VerdictBadge, verdictLabel } from "@/components/workbench/common";
import { CompareView } from "@/components/workbench/compare-view";
import { TraceDetail, orderStages } from "@/components/workbench/trace-view";
import comparison from "./fixtures/workbench/comparison.json";
import traceChat from "./fixtures/workbench/trace-chat.json";
import traceEval from "./fixtures/workbench/trace-eval.json";
import type { Comparison, TraceView } from "./workbench-api";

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
  it("enables promote for chat and disables it for eval traces", () => {
    render(<TraceDetail trace={chat} onPromote={() => {}} />);
    expect((screen.getByRole("button", { name: "Promote to golden draft" }) as HTMLButtonElement).disabled).toBe(false);
    cleanup();
    render(<TraceDetail trace={evalT} onPromote={() => {}} />);
    expect((screen.getByRole("button", { name: "Promote to golden draft" }) as HTMLButtonElement).disabled).toBe(true);
  });
});
