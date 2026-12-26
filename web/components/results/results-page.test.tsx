// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { EvaluationSummary } from "@/lib/workbench-api";
import { ResultsPage } from "./results-page";

const summary = vi.fn();
vi.mock("@/components/app-shell", () => ({ AppShell: ({ children }: { children: React.ReactNode }) => <main>{children}</main> }));
vi.mock("@/lib/workbench-api", async (load) => ({
  ...(await load<typeof import("@/lib/workbench-api")>()),
  getEvaluationSummary: (b: number) => summary(b),
}));
afterEach(cleanup);

const setup = { run_id: "r1", created_at: "", retriever: "vector", reranked: false, chunker: "fixed", baseline: true, mean: 0.62, n: 43, versus: null };
const counts = { judge_model: "j", answerable: 29, right: 24, partly: 1, wrong: 0, refused: 2, ungraded: 2, unanswerable: 6, correctly_refused: 6 };
const data = (over: Partial<typeof counts> = {}): EvaluationSummary => ({
  budget: 1000,
  theta: 0.5,
  test_sets: [{
    dataset: "fastapi", dataset_version: "v1", split: "dev",
    setups: [setup, { ...setup, run_id: "r2", retriever: "bm25", baseline: false, mean: 0.44, versus: { baseline_run_id: "r1", verdict: "worse", mean_diff: -0.17, low: -0.31, high: -0.04, n: 43 } }],
    answers: { run_id: "r3", model: "m", counts: { ...counts, ...over }, times: { n: 35, search_ms: 11, first_word_ms: 16500, writing_ms: 4100, check_ms: null } },
  }],
});
const show = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ResultsPage />
    </QueryClientProvider>,
  );
beforeEach(() => summary.mockReset().mockResolvedValue(data()));

describe("ResultsPage", () => {
  it("leads with the answers and says who graded them", async () => {
    show();
    expect((await screen.findByRole("heading", { level: 3, name: /24 of 29/ })).textContent).toBe("24 of 29 right on the FastAPI docs");
    expect(screen.getByText(/Another AI model graded them/)).toBeTruthy();
    expect(screen.queryByText("wrong")).toBeNull(); // no wrong answers, no empty entry
  });
  it("does not count answers that are still being graded as not right", async () => {
    summary.mockResolvedValue(data({ right: 6, ungraded: 20 }));
    show();
    expect((await screen.findByRole("heading", { level: 3, name: /^6 right/ })).textContent).toBe("6 right on the FastAPI docs, grading is not finished");
  });
  it("links each verdict to its comparison", async () => {
    show();
    const link = await screen.findByRole("link", { name: "clearly worse" });
    expect(link.getAttribute("href")).toBe("/workbench/compare?a=r1&b=r2&budget=1000");
    expect(link.title).toBe("\u221217 points, likely between \u221231 and \u22124");
  });
  it("reloads for another amount of text", async () => {
    show();
    fireEvent.click(await screen.findByRole("radio", { name: "2,000" }));
    expect(summary).toHaveBeenLastCalledWith(2000);
  });
  it("leaves out a step that was not timed", async () => {
    show();
    expect(await screen.findByText("17 s")).toBeTruthy();
    expect(screen.queryByText("checking")).toBeNull();
  });
  it("says what to do when there are no tests", async () => {
    summary.mockResolvedValue({ budget: 1000, theta: 0.5, test_sets: [] });
    show();
    expect(await screen.findByText(/No tests have been run yet/)).toBeTruthy();
  });
});
