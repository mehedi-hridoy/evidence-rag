/** Typed client for the workbench endpoints (brief #93, WP-B). Same envelope errors as api.ts. */
import { notifyUnauthorized, withAuth } from "./access-key";
import type { components } from "./api-schema";
import { API_BASE, ApiError, envelopeError } from "./api";

type Schema = components["schemas"];
const V1 = `${API_BASE}/api/v1`;

export { ApiError };

async function requestWithStatus<T>(path: string, init?: RequestInit): Promise<{ data: T; status: number }> {
  let res: Response;
  try {
    res = await fetch(`${V1}${path}`, withAuth(init));
  } catch {
    throw new ApiError(0, "network_error", "Cannot reach the server. If this keeps happening, something in your text or file may be blocked on the way.", true);
  }
  if (!res.ok) {
    let body: unknown = null;
    try {
      body = await res.json();
    } catch {
      /* non-JSON error body */
    }
    const error = envelopeError(res.status, body);
    if (res.status === 401) notifyUnauthorized(error.code, error.message);
    throw error;
  }
  return { data: (await res.json()) as T, status: res.status };
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  return (await requestWithStatus<T>(path, init)).data;
}

const enc = encodeURIComponent;

const post = (body?: unknown): RequestInit =>
  body === undefined
    ? { method: "POST" }
    : {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      };

function qs(
  params: Record<string, string | number | null | undefined>,
): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params))
    if (v != null && v !== "") q.set(k, String(v));
  const s = q.toString();
  return s ? `?${s}` : "";
}

// ---- types (copied from the brief) ----

export interface Metric {
  name: string;
  params: Record<string, number>;
  mean: number | null;
  n: number;
}
export type RunStatus = "completed" | "incomplete" | "running";
export interface RunCounts {
  total: number;
  done: number;
  failed: number;
  pending: number;
}
export interface RunBase {
  id: string;
  mode: "retrieval" | "answer";
  status: RunStatus;
  created_at: string;
  finished_at: string | null;
  collection: { id: string; name: string };
  build_id: string;
  dataset: string;
  dataset_version: string;
  split: string;
  git_commit: string;
  counts: RunCounts;
  metrics: Metric[];
}
export interface RunSummary extends RunBase {
  config: { hash: string; name: string | null; retriever: string | null };
}
export interface RunList {
  items: RunSummary[];
  next_cursor: string | null;
}
export interface RunDetail extends RunBase {
  config: {
    hash: string;
    name: string | null;
    body: Record<string, unknown> | null;
  };
  environment: Record<string, unknown>;
  metric_version: number;
  by_type: Array<{ type: string; n_questions: number; metrics: Metric[] }>;
  sensitivity: Array<{ theta: number; recall_at_budget: Metric; hit_at_budget: Metric }>;
  /** null for runs without language/register tags (#152). */
  splits: RunSplits | null;
  /** Answer runs only (#139); null or absent otherwise. */
  answer?: AnswerReport | null;
}
/** Generated from the API schema (#152). Empty cells: n_questions 0, mean null, n 0. */
export type RunSplits = Schema["RunSplitsOut"];
export type AnswerReport = Schema["AnswerReportOut"];
export type AnswerSplits = Schema["AnswerSplitsOut"];
export type SplitCell = { n_questions: number; metrics: Array<Pick<Metric, "name" | "mean" | "n">> };
export interface RunItem {
  question_id: string;
  question_type: string;
  answerable: boolean | null;
  status: "done" | "failed" | "pending";
  error: string | null;
  trace_id: string | null;
  query: string | null;
  values: Record<string, number | null>;
}
export interface RunItemPage {
  items: RunItem[];
  next_cursor: string | null;
}

export type Verdict = "b_better" | "a_better" | "no_detectable_difference";
export interface RunRef {
  id: string;
  created_at: string;
  build_id: string;
  config: { hash: string; name: string | null; retriever: string | null };
}
export interface Comparison {
  a: RunRef;
  b: RunRef;
  metric: { name: string; params: Record<string, number> };
  n: number;
  mean_a: number;
  mean_b: number;
  mean_diff: number;
  interval: {
    low: number;
    high: number;
    confidence: number;
    resamples: number;
    seed: number;
  };
  verdict: Verdict;
  wins: number;
  losses: number;
  ties: number;
  higher_is_better?: boolean;
  mcnemar: {
    metric: string;
    n: number;
    a_only: number;
    b_only: number;
    p_value: number;
  } | null;
  excluded: { missing_a: number; missing_b: number };
  stats_version: number;
  questions: Array<{
    question_id: string;
    question_type: string;
    value_a: number | null;
    value_b: number | null;
    diff: number | null;
    hit_a: boolean | null;
    hit_b: boolean | null;
    trace_a: string | null;
    trace_b: string | null;
  }>;
  /** Exploratory per-cell comparisons (ADR-0044); null when a run lacks strata or on golden v1. */
  splits?: CompareSplits | null;
}
export type CompareSplits = Schema["CompareSplitsOut"];

export interface TraceHit {
  chunk: string;
  rank: number;
  score: number;
}
export interface TraceChunk {
  document_id: string;
  filename: string;
  heading_path: string[];
  start: number;
  end: number;
  token_count: number;
  preview: string;
}
export interface TraceView {
  id: string;
  origin: "chat" | "eval";
  created_at: string;
  build_id: string;
  config_hash: string;
  query: string;
  rewritten_query: string | null;
  schema_version: number;
  stages: Record<string, unknown>;
  chunks: Record<string, TraceChunk>;
  llm_calls: Array<{
    stage: string;
    model: string;
    input_tokens: number;
    output_tokens: number;
    ms: number;
    cost_usd: number | null;
    cache_hit: boolean;
  }>;
  links: {
    run: { run_id: string; question_id: string } | null;
    chat: {
      conversation_id: string;
      message_id: string;
      generation_id: string;
    } | null;
  };
  draft_id: string | null;
}
export type GoldenDraft = Schema["GoldenDraftOut"];
export type EvaluationSummary = Schema["EvaluationSummaryOut"];
export type TestSet = Schema["TestSetOut"];
export type Setup = Schema["SetupOut"];
export type AnswerCounts = Schema["AnswerCountsOut"];
export type Similarities = Schema["SimilaritiesOut"];

// ---- fetchers ----

export interface SelectorParams {
  budget?: number;
  theta?: number;
}
export const BUDGETS = [500, 1000, 2000, 4000] as const;
export const THETAS = [0.3, 0.5, 0.7] as const;

export const listRuns = (cursor?: string | null, limit = 50) =>
  request<RunList>(`/runs${qs({ cursor, limit })}`);
export const getRun = (id: string, p: SelectorParams = {}) =>
  request<RunDetail>(`/runs/${enc(id)}${qs({ ...p })}`);
export const getRunItems = (
  id: string,
  p: SelectorParams = {},
  cursor?: string | null,
  limit = 200,
) =>
  request<RunItemPage>(`/runs/${enc(id)}/items${qs({ ...p, cursor, limit })}`);
export const getComparison = (a: string, b: string, p: SelectorParams & { metric?: string } = {}) =>
  request<Comparison>(`/comparisons${qs({ a, b, ...p })}`);
export const getTrace = (id: string) => request<TraceView>(`/traces/${enc(id)}`);
/** 201 = draft created now; 200 = the trace was already promoted (idempotent). */
export const promoteTrace = async (id: string): Promise<{ draft: GoldenDraft; created: boolean }> => {
  const { data, status } = await requestWithStatus<GoldenDraft>(`/traces/${enc(id)}/promote`, post());
  return { draft: data, created: status === 201 };
};
export const getEvaluationSummary = (budget: number) =>
  request<EvaluationSummary>(`/evaluation/summary${qs({ budget })}`);
/** How close every passage of a build is to `query`, nearest first. */
export const getSimilarities = (buildId: string, query: string) =>
  request<Similarities>(`/index-builds/${enc(buildId)}/similarities`, post({ query }));
