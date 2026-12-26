/** Why each passage of an answer was read (ADR-0070), from its stored trace. Pure. */
import type { Source } from "./chat-model";
import type { TraceView } from "./workbench-api";

export const REASONS = ["section", "word", "meaning", "between", "second_look"] as const;
export type Reason = (typeof REASONS)[number];

export interface Read {
  source: Source;
  /** Null when it was not recorded: an older answer, or a summary read from start to end. */
  reason: Reason | null;
  /** Its place among all passages of the collection, or null when that was not recorded. */
  place: number | null;
  heading: string | null;
}
export interface Found {
  /** The question as it was searched, when that is not what was typed. */
  searched: string | null;
  reads: Read[];
  /** Passages in the collection; 0 when not recorded. */
  total: number;
  ms: { search: number | null; write: number | null; check: number | null };
  /** Sentences the second step compared with their passages. */
  claims: number;
  /** The second step ran but did not finish. */
  unchecked: boolean;
}

const obj = (v: unknown) => (typeof v === "object" && v !== null ? (v as Record<string, unknown>) : {});
const num = (v: unknown) => (typeof v === "number" ? v : null);
const list = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);
const PAGE = /^Page \d+$/;

export function found(t: TraceView): Found {
  const { context, generate, verify, vector, bm25 } = t.stages as Record<string, unknown>;
  const c = obj(context);
  const reasons = list(c.reasons);
  const places = list(c.places);
  const reads = list(c.chunks).flatMap((id, i): Read[] => {
    const at = t.chunks[String(id)];
    if (!at) return []; // its document was deleted since
    const path = (at.heading_path ?? []).map(String);
    const title = path.filter((h) => !PAGE.test(h)).at(-1) ?? null;
    return [
      {
        source: {
          marker: `c${i + 1}`,
          chunk_id: String(id),
          document_id: at.document_id,
          filename: at.filename,
          start_char: at.start,
          end_char: at.end,
          heading_path: path,
        },
        reason: REASONS.find((r) => r === reasons[i]) ?? null,
        place: num(places[i]),
        heading: title,
      },
    ];
  });
  const times = [obj(vector).ms, obj(bm25).ms].map(num).filter((v) => v !== null);
  const query = t.rewritten_query;
  return {
    searched: query && query !== t.query ? query : null,
    reads,
    total: num(c.passages) ?? 0,
    ms: {
      search: times.length ? times.reduce((a, b) => a + b, 0) : null,
      write: num(obj(generate).total_ms),
      check: num(obj(verify).ms),
    },
    claims: num(obj(verify).claims) ?? 0,
    unchecked: Boolean(obj(verify).error),
  };
}

/** The passages in `cells` equal parts of the collection: a long book does not fit one by one. */
export function strip(f: Found, cells = 96): Array<Read | null> {
  const n = Math.min(f.total, cells);
  const out: Array<Read | null> = Array(n).fill(null);
  for (const r of [...f.reads].reverse()) {
    if (r.place !== null && n > 0) out[Math.floor((r.place * n) / f.total)] = r; // the first read wins
  }
  return out;
}
