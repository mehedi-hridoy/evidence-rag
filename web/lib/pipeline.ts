/**
 * What happened to one question, step by step (ADR-0057). Pure. Built from the live event stream
 * or from a stored trace; every value comes from the server.
 */
import type { ApiGeneration } from "./api";
import type { TraceHit, TraceView } from "./workbench-api";

export type Stage = "rewrite" | "search" | "read" | "write" | "done";

export interface Candidate {
  rank: number;
  chunkId: string;
  filename: string;
  heading: string[];
  score: number;
  tokens: number;
  preview: string;
  /** "c1" .. when it was given to the model, else null. */
  marker: string | null;
}

export interface Checked {
  start: number;
  end: number;
  verdict: string | null;
}

export interface Times {
  rewrite: number | null;
  search: number | null;
  firstWord: number | null;
  writing: number | null;
  check: number | null;
}

export interface Pipeline {
  question: string;
  stage: Stage;
  outcome: "running" | "completed" | "cancelled" | "failed";
  error: string | null;
  buildId: string | null;
  /** The text searched with; differs from the question when a follow-up was rewritten. */
  query: string | null;
  rewritten: string | null;
  candidates: Candidate[];
  text: string;
  sentences: Checked[];
  checkError: string | null;
  finishReason: string | null;
  times: Times;
}

const NO_TIMES: Times = { rewrite: null, search: null, firstWord: null, writing: null, check: null };

/** Shared on purpose: a new empty list on every replay frame would restart the map's movement. */
export const NO_CANDIDATES: Candidate[] = [];

export const asked = (question: string, followUp: boolean): Pipeline => ({
  question,
  stage: followUp ? "rewrite" : "search",
  outcome: "running",
  error: null,
  buildId: null,
  query: null,
  rewritten: null,
  candidates: NO_CANDIDATES,
  text: "",
  sentences: [],
  checkError: null,
  finishReason: null,
  times: NO_TIMES,
});

type Json = Record<string, unknown>;
const obj = (v: unknown): Json => (typeof v === "object" && v !== null ? (v as Json) : {});
const str = (v: unknown) => (typeof v === "string" ? v : null);
const num = (v: unknown) => (typeof v === "number" ? v : null);
const list = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);

function toCandidate(v: unknown): Candidate {
  const c = obj(v);
  return {
    rank: num(c.rank) ?? 0,
    chunkId: str(c.chunk_id) ?? "",
    filename: str(c.filename) ?? "",
    heading: list(c.heading_path).map(String),
    score: num(c.score) ?? 0,
    tokens: num(c.token_count) ?? 0,
    preview: str(c.preview) ?? "",
    marker: str(c.marker),
  };
}

function toChecked(v: unknown): Checked {
  const s = obj(v);
  return { start: num(s.start) ?? 0, end: num(s.end) ?? 0, verdict: str(s.verdict) };
}

/** One live event. Unknown events change nothing. */
export function onEvent(p: Pipeline, type: string, payload: Json): Pipeline {
  switch (type) {
    case "retrieval.completed": {
      const rewrite = obj(payload.rewrite);
      const query = str(payload.query);
      return {
        ...p,
        stage: "read",
        buildId: str(payload.build_id),
        query,
        rewritten: query !== null && query !== p.question ? query : null,
        candidates: list(payload.candidates).map(toCandidate),
        times: {
          ...p.times,
          rewrite: rewrite.skipped === true ? null : num(rewrite.ms),
          search: num(payload.ms),
        },
      };
    }
    case "message.delta":
      return { ...p, stage: "write", text: p.text + (str(payload.text) ?? "") };
    case "message.completed":
      return { ...p, finishReason: str(payload.finish_reason) };
    case "verification.completed":
      return {
        ...p,
        stage: "done",
        outcome: "completed",
        sentences: list(payload.sentences).map(toChecked),
        checkError: str(payload.error),
      };
    case "generation.cancelled":
      return { ...p, stage: "done", outcome: "cancelled" };
    case "generation.failed":
      return {
        ...p,
        stage: "done",
        outcome: "failed",
        error: str(payload.message) ?? "The answer failed.",
      };
    default:
      return p;
  }
}

const hitsOf = (stage: unknown): TraceHit[] | null => {
  const hits = obj(stage).hits;
  return Array.isArray(hits) ? (hits as TraceHit[]) : null;
};

function sentencesOf(g: Pick<ApiGeneration, "citations"> | null): Checked[] {
  const seen = new Map<number, Checked>();
  for (const c of g?.citations ?? []) {
    seen.set(c.sentence_idx, { start: c.sentence_start, end: c.sentence_end, verdict: c.verdict });
  }
  return [...seen.entries()].sort((a, b) => a[0] - b[0]).map(([, s]) => s);
}

/** A stored answer. `generation` is the chat answer the trace belongs to (null for test runs). */
export function fromTrace(t: TraceView, generation: ApiGeneration | null): Pipeline {
  const s = t.stages;
  const hits = hitsOf(s.reranked) ?? hitsOf(s.fused) ?? hitsOf(s.vector) ?? hitsOf(s.bm25) ?? [];
  const chosen = list(obj(s.context).chunks).map(String);
  const generate = obj(s.generate);
  const verify = obj(s.verify);
  const rewrite = obj(s.rewrite);
  const first = num(generate.first_token_ms);
  const total = num(generate.total_ms);
  const status = generation?.status;
  const searched = ["vector", "bm25", "fused", "reranked"]
    .map((k) => num(obj(s[k]).ms))
    .filter((v) => v !== null);
  return {
    question: t.query,
    stage: "done",
    outcome: status === "cancelled" || status === "failed" ? status : "completed",
    error: status === "failed" ? "This answer failed before it was finished." : null,
    buildId: t.build_id,
    query: t.rewritten_query ?? t.query,
    rewritten: t.rewritten_query !== null && t.rewritten_query !== t.query ? t.rewritten_query : null,
    candidates: hits.map((h, i) => {
      const c = t.chunks[h.chunk];
      const at = chosen.indexOf(h.chunk);
      return {
        rank: i + 1,
        chunkId: h.chunk,
        filename: c?.filename ?? "",
        heading: c?.heading_path ?? [],
        score: h.score,
        tokens: c?.token_count ?? 0,
        preview: c?.preview ?? "",
        marker: at < 0 ? null : `c${at + 1}`,
      };
    }),
    text: generation?.text ?? str(generate.text) ?? "",
    // Chat verdicts are stored with the answer, those of a test run in its trace.
    sentences: generation ? sentencesOf(generation) : list(verify.verdicts).map(toChecked),
    checkError: str(verify.error),
    finishReason: str(generate.finish_reason),
    times: {
      rewrite: rewrite.skipped === true ? null : num(rewrite.latency_ms),
      search: searched.length ? searched.reduce((a, b) => a + b, 0) : null,
      firstWord: first,
      writing: first !== null && total !== null ? total - first : null,
      check: num(verify.ms),
    },
  };
}

/** A greeting was answered with a fixed reply: nothing was searched and no model ran. */
export const isFixedReply = (p: Pipeline) => p.finishReason === "small_talk";

export interface CheckSummary {
  supported: number;
  total: number;
}
/** Sentences that got a verdict, and how many of them their passage backs. */
export function checkSummary(p: Pipeline): CheckSummary {
  const checked = p.sentences.filter((s) => s.verdict !== null);
  return { supported: checked.filter((s) => s.verdict === "supported").length, total: checked.length };
}

// ---- replay ----

const REWRITE_MS = 1400;
const SEARCH_MS = 700;
const READ_MS = 2600;
const WRITE_MS = 3000;

/** False when it ended (or was a fixed reply) before a search result was recorded. */
export const hasSearched = (p: Pipeline) => p.times.search !== null || p.candidates.length > 0;

export function replayLength(full: Pipeline): number {
  if (isFixedReply(full) || !hasSearched(full)) return 0; // never play a search that did not happen
  return (full.rewritten ? REWRITE_MS : 0) + SEARCH_MS + READ_MS + (full.text ? WRITE_MS : 0);
}

/** The state `elapsed` ms into the replay: the same states a live answer goes through. */
export function replayAt(full: Pipeline, elapsed: number): Pipeline {
  if (elapsed >= replayLength(full)) return full;
  const start: Pipeline = { ...asked(full.question, full.rewritten !== null), buildId: full.buildId, query: full.query };
  let t = elapsed;
  if (full.rewritten) {
    if (t < REWRITE_MS) return start;
    t -= REWRITE_MS;
  }
  const searching = { ...start, stage: "search" as const, rewritten: full.rewritten };
  if (t < SEARCH_MS) return { ...searching, times: { ...NO_TIMES, rewrite: full.times.rewrite } };
  t -= SEARCH_MS;
  const read: Pipeline = {
    ...searching,
    stage: "read",
    candidates: full.candidates,
    times: { ...NO_TIMES, rewrite: full.times.rewrite, search: full.times.search },
  };
  if (t < READ_MS) return read;
  t -= READ_MS;
  // Whole words, so that a citation or a Bangla letter is never cut in half.
  const cut = Math.floor((full.text.length * t) / WRITE_MS);
  const space = full.text.indexOf(" ", cut);
  return {
    ...read,
    stage: "write",
    text: space < 0 ? full.text : full.text.slice(0, space),
    times: { ...read.times, firstWord: full.times.firstWord },
  };
}

/** 28 ms, 1.4 s, 14 s. */
export function fmtMs(ms: number): string {
  if (ms < 1000) return `${Math.max(1, Math.round(ms))} ms`;
  const s = ms / 1000;
  return s < 9.95 ? `${s.toFixed(1)} s` : `${Math.round(s)} s`;
}
