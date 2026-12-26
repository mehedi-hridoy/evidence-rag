/** Pure chat state logic: SSE event reducer, REST->view mapping, citation text splitting. */
import type { ApiCitation, ApiLanguage, ApiMessage, GenerationStatus } from "./api";

export interface Source {
  marker: string;
  chunk_id: string | null;
  document_id: string | null;
  filename: string | null;
  start_char: number | null;
  end_char: number | null;
  heading_path?: string[];
  /** "Viruses, page 5", from the stored answer. */
  location?: string | null;
  /** Set when a citation is opened: the answer sentences that cite this source. */
  claims?: string[];
}

export interface GenerationError {
  code: string;
  message: string;
  retryable: boolean;
}

export interface ChatMessage {
  id: string;
  seq: number;
  role: "user" | "assistant";
  text: string;
  status: GenerationStatus;
  generationId: string | null;
  /** Sources by marker, from retrieval.completed (live) or the persisted citations. */
  sources: Record<string, Source>;
  error: GenerationError | null;
  finishReason: string | null;
  /** Link target for the trace viewer; null until the generation is persisted. */
  traceId: string | null;
  /** Sentences the verifier flagged (anything but supported), as ranges in `text`. */
  unsupported: Array<{ start: number; end: number; verdict?: string }>;
  /** Generations kept for this message (regenerate keeps the older ones). */
  generationCount?: number;
  /** Server-computed language of `text`; absent while streaming (the UI then falls back to detectLang). */
  language?: ApiLanguage;
}

export const TERMINAL_EVENTS = new Set([
  "verification.completed",
  "generation.cancelled",
  "generation.failed",
]);
export const isTerminalEvent = (type: string) => TERMINAL_EVENTS.has(type);

type Payload = Record<string, unknown>;

function str(v: unknown): string | null {
  return typeof v === "string" ? v : null;
}
function num(v: unknown): number | null {
  return typeof v === "number" ? v : null;
}

function toSource(c: Payload): Source | null {
  const marker = str(c.marker);
  if (!marker) return null;
  const out: Source = {
    marker,
    chunk_id: str(c.chunk_id),
    document_id: str(c.document_id),
    filename: str(c.filename),
    start_char: num(c.start_char),
    end_char: num(c.end_char),
  };
  // Omit (not undefined) when absent so a spread merge cannot wipe an earlier value.
  if (Array.isArray(c.heading_path)) out.heading_path = c.heading_path.map(String);
  return out;
}

/** Apply one SSE event to an assistant message. Unknown events are ignored. */
export function applyEvent(m: ChatMessage, type: string, p: Payload): ChatMessage {
  switch (type) {
    case "retrieval.completed": {
      const sources = { ...m.sources };
      if (Array.isArray(p.chunks)) {
        for (const c of p.chunks) {
          const s = c && typeof c === "object" ? toSource(c as Payload) : null;
          if (s) sources[s.marker] = s;
        }
      }
      // Known before the first word, and kept if the answer is stopped (ADR-0065).
      return { ...m, sources, finishReason: p.general === true ? "general" : m.finishReason };
    }
    case "message.delta":
      return { ...m, text: m.text + (str(p.text) ?? "") };
    case "message.completed":
      return { ...m, finishReason: str(p.finish_reason) };
    case "verification.completed": {
      // Resolved citations (with chunk spans) replace the retrieval-time guesses.
      const sources = { ...m.sources };
      if (Array.isArray(p.sentences)) {
        for (const s of p.sentences) {
          const cites = (s as Payload)?.citations;
          if (!Array.isArray(cites)) continue;
          for (const c of cites) {
            const src = toSource(c as Payload);
            if (src) sources[src.marker] = { ...sources[src.marker], ...src, filename: src.filename ?? sources[src.marker]?.filename ?? null };
          }
        }
      }
      return { ...m, sources, unsupported: flaggedFromSentences(p.sentences), status: "completed" };
    }
    case "generation.cancelled":
      return { ...m, status: "cancelled" };
    case "generation.failed":
      return {
        ...m,
        status: "failed",
        error: {
          code: str(p.code) ?? "internal_error",
          message: str(p.message) ?? "Generation failed",
          retryable: p.retryable === true,
        },
      };
    default:
      return m;
  }
}

/** Stored answers carry only the failure code. Same texts as `FAILURE_MESSAGES` in the API. */
const FAILURES: Record<string, [message: string, retryable: boolean]> = {
  llm_timeout: ["The model took too long to answer.", true],
  llm_rate_limited: ["The model provider is rate limiting requests.", true],
  llm_provider_error: ["The model provider failed.", true],
  search_unavailable: ["Search is not available right now. Try again in a minute.", true],
  llm_bad_request: ["The model rejected the request.", false],
  llm_error: ["The model failed.", false],
  context_overflow: ["The question and its sources do not fit the model's context budget.", false],
  interrupted: ["The server restarted or shut down during this answer.", true],
  internal_error: ["Internal error while generating the answer.", false],
};

function errorFromApi(e: unknown): GenerationError | null {
  if (e == null) return null;
  if (typeof e === "string") {
    const known = Object.hasOwn(FAILURES, e) ? FAILURES[e] : undefined;
    return known
      ? { code: e, message: known[0], retryable: known[1] }
      : { code: "error", message: e, retryable: false };
  }
  if (typeof e === "object") {
    const o = e as Payload;
    return {
      code: str(o.code) ?? "error",
      message: str(o.message) ?? "Generation failed",
      retryable: o.retryable === true,
    };
  }
  return null;
}

export function citationsToSources(cs: ApiCitation[]): Record<string, Source> {
  const out: Record<string, Source> = {};
  for (const c of cs) {
    if (!c.marker) continue; // sentinel row of an uncited sentence
    out[c.marker] = {
      marker: c.marker,
      chunk_id: c.chunk_id,
      document_id: c.document_id,
      filename: c.filename,
      start_char: c.start_char,
      end_char: c.end_char,
      location: c.location,
    };
  }
  return out;
}

export interface Flagged {
  start: number;
  end: number;
  verdict?: string;
}

/** v1 flags and never removes: every verdict except "supported" is marked. */
export function isFlagged(verdict: unknown): verdict is string {
  return typeof verdict === "string" && verdict !== "supported";
}

/** Flagged sentences from the `sentences` of a verification.completed payload. */
export function flaggedFromSentences(sentences: unknown): Flagged[] {
  if (!Array.isArray(sentences)) return [];
  const out: Flagged[] = [];
  for (const s of sentences) {
    const o = (s ?? {}) as Payload;
    const start = num(o.start);
    const end = num(o.end);
    if (isFlagged(o.verdict) && start !== null && end !== null) out.push({ start, end, verdict: o.verdict });
  }
  return out;
}

/** Flagged sentences from reloaded citation rows (one verdict per sentence, repeated per row). */
export function flaggedFromCitations(cs: ApiCitation[]): Flagged[] {
  const seen = new Set<string>();
  const out: Flagged[] = [];
  for (const c of cs) {
    if (!isFlagged(c.verdict)) continue;
    const k = `${c.sentence_start}:${c.sentence_end}`;
    if (seen.has(k)) continue;
    seen.add(k);
    out.push({ start: c.sentence_start, end: c.sentence_end, verdict: c.verdict });
  }
  return out;
}

export const ABSTAIN_PHRASES: readonly string[] = [
  "I could not find this in your documents.",
  "আপনার নথিগুলোতে এর উত্তর পাওয়া যায়নি।",
];
export const ABSTAIN_PHRASE = ABSTAIN_PHRASES[0];

/** Mirrors backend normalise_abstention (ADR-0040 section 10): markers, NFC, casefold,
 * whitespace, surrounding quotes, final "." or danda. */
export function normaliseAbstention(text: string): string {
  const quotes = /^["'\u201c\u201d\u2018\u2019\u00ab\u00bb\s]+|["'\u201c\u201d\u2018\u2019\u00ab\u00bb\s]+$/g;
  let t = text.replace(/\s*\[c\d+\]/g, "").normalize("NFC").toLowerCase();
  t = t.split(/\s+/).filter(Boolean).join(" ").replace(quotes, "");
  t = t.replace(/[.\u0964]+$/, "").trimEnd();
  return t.replace(quotes, "");
}

const NORMALISED_ABSTAIN = new Set(ABSTAIN_PHRASES.map(normaliseAbstention));

/** True when the engine declined to answer (no usable context), not a normal answer. */
export function isAbstain(m: Pick<ChatMessage, "text" | "finishReason" | "role">): boolean {
  if (m.role !== "assistant") return false;
  return m.finishReason === "no_context" || NORMALISED_ABSTAIN.has(normaliseAbstention(m.text));
}

interface MdNode {
  type: string;
  value?: string;
  url?: string;
  children?: MdNode[];
}

/**
 * Remark plugin: turn `[c1, c2]` in plain text nodes into `cite:` link nodes. Code, inline code
 * and existing links are untouched because only `text` nodes are rewritten.
 */
export function remarkCitations() {
  const walk = (node: MdNode) => {
    if (!node.children || node.type === "link" || node.type === "linkReference") return;
    const next: MdNode[] = [];
    for (const child of node.children) {
      if (child.type !== "text" || child.value === undefined) {
        walk(child);
        next.push(child);
        continue;
      }
      for (const part of splitCitations(child.value)) {
        if (part.kind === "text") next.push({ type: "text", value: part.text });
        else {
          part.markers.forEach((mk, i) => {
            if (i > 0) next.push({ type: "text", value: " " });
            next.push({ type: "link", url: `cite:${mk}`, children: [{ type: "text", value: mk }] });
          });
        }
      }
    }
    node.children = next;
  };
  return (tree: MdNode) => walk(tree);
}

const KNOWN: GenerationStatus[] = ["streaming", "completed", "cancelled", "failed"];

export function fromApiMessage(m: ApiMessage): ChatMessage {
  const g = m.generation;
  const status = g && KNOWN.includes(g.status) ? g.status : "completed";
  return {
    id: m.id,
    seq: m.seq,
    role: m.role,
    text: m.role === "user" ? (m.content ?? "") : (g?.text ?? m.content ?? ""),
    status,
    generationId: g?.id ?? null,
    sources: g ? citationsToSources(g.citations ?? []) : {},
    error: g ? errorFromApi(g.error) : null,
    finishReason: g?.finish_reason ?? null,
    traceId: g?.trace_id ?? null,
    unsupported: g ? flaggedFromCitations(g.citations ?? []) : [],
    generationCount: m.generation_count ?? (g ? 1 : 0),
    // Omit (not undefined) when the server sent none, so deep-equality merges stay stable.
    ...((g?.language ?? m.language) ? { language: (g?.language ?? m.language) as ApiLanguage } : {}),
  };
}

/**
 * Server rows override local ones by id; the result is ordered by seq. A fetched row equal to
 * the local one keeps the local object, so memoized message components do not re-render.
 */
export function mergeMessages(existing: ChatMessage[], fetched: ChatMessage[]): ChatMessage[] {
  const byId = new Map(existing.map((m) => [m.id, m]));
  for (const m of fetched) {
    const old = byId.get(m.id);
    byId.set(m.id, old && JSON.stringify(old) === JSON.stringify(m) ? old : m);
  }
  return [...byId.values()].sort((a, b) => a.seq - b.seq);
}

export type TextPart =
  | { kind: "text"; text: string }
  | { kind: "cite"; markers: string[]; raw: string };

const CITE_RE = /\[(c\d+(?:\s*,\s*c\d+)*)\]/g;

/** Split answer text into plain text and `[c1]`, `[c1, c2]` marker groups. */
export function splitCitations(text: string): TextPart[] {
  const parts: TextPart[] = [];
  let last = 0;
  for (const m of text.matchAll(CITE_RE)) {
    const at = m.index ?? 0;
    if (at > last) parts.push({ kind: "text", text: text.slice(last, at) });
    parts.push({ kind: "cite", markers: m[1].split(/\s*,\s*/), raw: m[0] });
    last = at + m[0].length;
  }
  if (last < text.length) parts.push({ kind: "text", text: text.slice(last) });
  return parts;
}

/** Friendly text for the API error codes the chat flow can hit. */
export function describeSendError(code: string, fallback: string): string {
  switch (code) {
    case "generation_in_progress":
      return "A response is already being generated for this conversation.";
    case "collection_not_indexed":
      return "This collection has no index yet. Build the index first.";
    case "index_incompatible":
      return "The collection index was built with a different embedding model. Rebuild the index.";
    case "collection_not_found":
    case "conversation_not_found":
      return "That item no longer exists.";
    default:
      return fallback;
  }
}
