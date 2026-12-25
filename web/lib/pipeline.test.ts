import { describe, expect, it } from "vitest";
import traceChat from "./fixtures/workbench/trace-chat.json";
import type { ApiGeneration } from "./api";
import { asked, checkSummary, fmtMs, fromTrace, isFixedReply, onEvent, replayAt, replayLength } from "./pipeline";
import type { TraceView } from "./workbench-api";

const trace = traceChat as unknown as TraceView;
const cite = (idx: number, verdict: string | null) => ({
  sentence_idx: idx, sentence_start: idx * 10, sentence_end: idx * 10 + 9, marker: "c1", chunk_id: null,
  document_id: null, filename: null, start_char: null, end_char: null, verdict,
});
const generation = {
  id: "g1", status: "completed", text: "Types are int and str [c1]. They convert.", finish_reason: "stop",
  error: null, trace_id: "t", started_at: "", finished_at: "", citations: [cite(0, "supported"), cite(0, "supported"), cite(1, "uncited")],
} as ApiGeneration;

describe("a live answer", () => {
  const found = {
    ms: 31, build_id: "b1", query: "types of path parameters",
    rewrite: { original: "and its types?", rewritten: "types of path parameters", ms: 900, skipped: false, fallback: false },
    candidates: [
      { rank: 1, chunk_id: "x", filename: "a.md", heading_path: ["Path"], score: 0.9, token_count: 200, preview: "p", marker: "c1" },
      { rank: 2, chunk_id: "y", filename: "b.md", heading_path: [], score: 0.8, token_count: 300, preview: "q", marker: null },
    ],
  };
  it("goes through the steps as the events arrive", () => {
    let p = asked("and its types?", true);
    expect(p.stage).toBe("rewrite");
    p = onEvent(p, "generation.started", {});
    expect(p.stage).toBe("rewrite");
    p = onEvent(p, "retrieval.completed", found);
    expect([p.stage, p.rewritten, p.times.rewrite, p.times.search]).toEqual(["read", "types of path parameters", 900, 31]);
    expect(p.candidates.map((c) => c.marker)).toEqual(["c1", null]);
    p = onEvent(p, "message.delta", { text: "Int " });
    p = onEvent(p, "message.delta", { text: "and str." });
    expect([p.stage, p.text]).toEqual(["write", "Int and str."]);
    p = onEvent(p, "message.completed", { finish_reason: "stop" });
    p = onEvent(p, "verification.completed", { sentences: [{ start: 0, end: 12, verdict: "supported" }] });
    expect([p.stage, p.outcome]).toEqual(["done", "completed"]);
    expect(checkSummary(p)).toEqual({ supported: 1, total: 1 });
  });
  it("does not claim a rewrite when the question was searched as it is", () => {
    const p = onEvent(asked("q", false), "retrieval.completed", { ...found, query: "q", rewrite: { ms: 0, skipped: true } });
    expect([p.rewritten, p.times.rewrite]).toEqual([null, null]);
  });
  it("ends on a stop and on a failure", () => {
    expect(onEvent(asked("q", false), "generation.cancelled", {}).outcome).toBe("cancelled");
    const failed = onEvent(asked("q", false), "generation.failed", { message: "Too slow." });
    expect([failed.stage, failed.outcome, failed.error]).toEqual(["done", "failed", "Too slow."]);
  });
  it("survives an older server that sends no candidates", () => {
    const p = onEvent(asked("q", false), "retrieval.completed", { ms: 5, chunks: [] });
    expect([p.candidates, p.buildId]).toEqual([[], null]);
  });
});

describe("a stored answer", () => {
  const p = fromTrace(trace, generation);
  it("uses the final ranking and marks what the model was given", () => {
    expect(p.candidates.map((c) => [c.rank, c.filename, c.marker])).toEqual([[1, "path-params.md", "c1"], [2, "intro.md", null]]);
    expect(p.query).toBe("What are the types of path parameters in FastAPI?");
    expect(p.times).toEqual({ rewrite: null, search: 15.7, firstWord: 300, writing: 1200, check: null });
  });
  it("counts each sentence once", () => {
    expect(checkSummary(p)).toEqual({ supported: 1, total: 2 });
  });
  it("works without a chat answer", () => {
    expect(fromTrace(trace, null).text).toBe("");
  });
  it("takes the verdicts of a test run from its trace", () => {
    const verify = { ms: 5, verdicts: [{ start: 0, end: 9, verdict: "supported" }, { start: 10, end: 19, verdict: "uncited" }] };
    const p = fromTrace({ ...trace, stages: { ...trace.stages, verify } }, null);
    expect(checkSummary(p)).toEqual({ supported: 1, total: 2 });
  });
  it("knows a fixed reply", () => {
    expect(isFixedReply(fromTrace({ ...trace, stages: { generate: { finish_reason: "small_talk" } } }, null))).toBe(true);
  });
});

describe("replay", () => {
  const full = fromTrace(trace, generation);
  const states = Array.from({ length: 200 }, (_, i) => replayAt(full, (replayLength(full) * i) / 199));
  it("does not play a search that never happened", () => {
    const greeting = fromTrace({ ...trace, stages: { generate: { finish_reason: "small_talk" } } }, null);
    expect(replayAt(greeting, 0)).toBe(greeting);
    const early = fromTrace({ ...trace, stages: {} }, { ...generation, status: "cancelled", text: "" });
    expect(replayAt(early, 0)).toBe(early);
  });
  it("keeps one empty list while searching, so that the map is not restarted", () => {
    expect(replayAt(full, 10).candidates).toBe(replayAt(full, 80).candidates);
  });
  it("passes through every step in order and ends on the stored answer", () => {
    expect([...new Set(states.map((s) => s.stage))]).toEqual(["rewrite", "search", "read", "write", "done"]);
    expect(states.at(-1)).toBe(full);
  });
  it("only ever shows text that the answer starts with, in whole words", () => {
    for (const s of states) {
      expect(full.text.startsWith(s.text)).toBe(true);
      if (s.text) expect([undefined, " "]).toContain(full.text[s.text.length]);
    }
  });
  it("shows no time before its step is over", () => {
    expect(states[0].times.search).toBeNull();
    expect(states.find((s) => s.stage === "read")!.times.firstWord).toBeNull();
  });
});

it("fmtMs reads well at every size", () => {
  expect([0.2, 28.4, 1430, 9960, 44504].map(fmtMs)).toEqual(["1 ms", "28 ms", "1.4 s", "10 s", "45 s"]);
});
