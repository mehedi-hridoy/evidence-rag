// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { asked, type Pipeline } from "@/lib/pipeline";
import { PipelineView } from "./pipeline-view";

const similarities = vi.fn();
vi.mock("@/lib/workbench-api", async (load) => ({
  ...(await load<typeof import("@/lib/workbench-api")>()),
  getSimilarities: (...a: unknown[]) => similarities(...a),
}));

beforeEach(() => {
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
  similarities.mockResolvedValue({
    total: 1995, documents: [{ id: "d", filename: "a.md" }], chunk_ids: ["x", "y"], document_index: [0, 0], scores: [0.9, 0.7],
  });
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const candidate = (rank: number, chunkId: string, marker: string | null) => ({
  rank, chunkId, filename: `${chunkId}.md`, heading: ["Part"], score: 1 - rank / 10, tokens: 200, preview: `text of ${chunkId}`, marker,
});
const done: Pipeline = {
  ...asked("How long?", false),
  stage: "done", outcome: "completed", buildId: "b", query: "How long?",
  candidates: [candidate(1, "x", "c1"), candidate(2, "y", null)],
  text: "Thirty days [c1]. Maybe more.",
  sentences: [{ start: 0, end: 17, verdict: "supported" }, { start: 18, end: 29, verdict: "uncited" }],
  finishReason: "stop",
  times: { rewrite: null, search: 28, firstWord: 14000, writing: 5000, check: 400 },
};
const show = (p: Pipeline) =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <PipelineView p={p} />
    </QueryClientProvider>,
  );
const state = (title: string) => screen.getByRole("heading", { name: new RegExp(`^${title}`) }).closest("li")!.dataset.state;

describe("PipelineView", () => {
  it("tells what every step did, with the recorded times", async () => {
    show(done);
    expect(await screen.findByText(/all 1,995 passages and kept the 2 best/)).toBeTruthy();
    expect(screen.getByText(/1 of the 2 fit in the space there is/)).toBeTruthy();
    expect(screen.getByText("1 of 2 statements are backed by the passages they cite.")).toBeTruthy();
    expect(screen.getByText("Maybe more.")).toBeTruthy(); // the sentence that is not backed
    expect(screen.getAllByText("14 s").length).toBeGreaterThan(0);
    expect(similarities).toHaveBeenCalledWith("b", "How long?");
  });
  it("points out the same passage from the answer and from the list", () => {
    show(done);
    const [listed, chip] = screen.getAllByRole("button", { name: /^c1/ });
    fireEvent.click(chip);
    expect(listed.getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByText(/text of x/)).toBeTruthy();
    fireEvent.click(listed);
    expect(chip.getAttribute("aria-pressed")).toBe("false");
  });
  it("shows one step in progress at a time", () => {
    const { rerender } = show(asked("How long?", false));
    expect([state("Search"), state("Pick"), state("Write"), state("Check")]).toEqual(["active", "waiting", "waiting", "waiting"]);
    rerender(
      <QueryClientProvider client={new QueryClient()}>
        <PipelineView p={{ ...done, stage: "read", outcome: "running", text: "", sentences: [] }} />
      </QueryClientProvider>,
    );
    expect([state("Search"), state("Pick"), state("Write"), state("Check")]).toEqual(["done", "done", "active", "waiting"]);
    expect(screen.queryByText("Where the time went")).toBeNull();
  });
  it("shows the rewritten question only when there was a rewrite", () => {
    show(done);
    expect(screen.queryByText("Make the question clear")).toBeNull();
    cleanup();
    show({ ...done, rewritten: "How long is the refund window?", times: { ...done.times, rewrite: 900 } });
    expect(screen.getByText("How long is the refund window?")).toBeTruthy();
  });
  it("shows the reason when it failed before the first word", () => {
    show({ ...done, outcome: "failed", error: "The model provider failed.", text: "", sentences: [], times: { ...done.times, firstWord: null, writing: null, check: null } });
    expect(screen.getByRole("alert").textContent).toBe("The model provider failed.");
    expect(state("Write")).toBe("ended");
    expect(screen.queryByText(/Check it/)).toBeNull();
  });
  it("claims no search result when it ended before there was one", () => {
    show({ ...asked("q", false), stage: "done", outcome: "cancelled" });
    expect(state("Search")).toBe("ended");
    expect(screen.queryByText(/No passage was found|Pick what/)).toBeNull();
  });
  it("tells an unavailable check from a check without findings", () => {
    show({ ...done, sentences: [{ start: 0, end: 17, verdict: null }] });
    expect(screen.getByText("The check was not available for this answer.")).toBeTruthy();
    cleanup();
    show({ ...done, text: "I could not find this in your documents.", sentences: [] });
    expect(screen.getByText(/there is nothing to check/)).toBeTruthy();
  });
  it("says so when an answer was stopped or failed", () => {
    show({ ...done, outcome: "cancelled", sentences: [] });
    expect(screen.getByText(/You stopped the answer/)).toBeTruthy();
    cleanup();
    show({ ...done, outcome: "failed", error: "The model took too long to answer.", sentences: [] });
    expect(screen.getByRole("alert").textContent).toBe("The model took too long to answer.");
  });
  it("keeps the steps when the map cannot be loaded", async () => {
    similarities.mockRejectedValue(new Error("no"));
    show(done);
    expect(await screen.findByText(/The map could not be loaded/)).toBeTruthy();
    expect(screen.getByText(/kept the 2 best/)).toBeTruthy();
  });
  it("explains why the answer of a removed chat is missing", () => {
    show({ ...done, text: "", sentences: [] });
    expect(screen.getAllByText(/The chat was removed/)).toHaveLength(2);
  });
  it("says that a general answer used no passages", () => {
    show({ ...done, finishReason: "general" });
    expect(screen.getByText(/no passages were used/)).toBeTruthy();
    expect(screen.queryByRole("img")).toBeNull();
  });
  it("explains a fixed reply instead of showing steps", () => {
    show({ ...done, finishReason: "small_talk" });
    expect(screen.getByText(/fixed reply/)).toBeTruthy();
    expect(screen.queryByRole("img")).toBeNull();
  });
});
