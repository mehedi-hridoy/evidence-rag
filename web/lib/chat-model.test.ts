import { describe, expect, it } from "vitest";
import {
  applyEvent,
  remarkCitations,
  isAbstain,
  describeSendError,
  fromApiMessage,
  isTerminalEvent,
  mergeMessages,
  splitCitations,
  type ChatMessage,
} from "./chat-model";

const blank = (over: Partial<ChatMessage> = {}): ChatMessage => ({
  id: "a",
  seq: 2,
  role: "assistant",
  text: "",
  status: "streaming",
  generationId: "g",
  sources: {},
  error: null,
  finishReason: null,
  traceId: null,
  unsupported: [],
  ...over,
});

describe("applyEvent", () => {
  it("accumulates deltas and ignores unknown/heartbeat events", () => {
    let m = blank();
    m = applyEvent(m, "message.delta", { seq: 3, text: "Path " });
    m = applyEvent(m, "heartbeat", {});
    m = applyEvent(m, "message.delta", { seq: 4, text: "params [c1]." });
    expect(m.text).toBe("Path params [c1].");
    expect(m.status).toBe("streaming");
  });

  it("records sources from retrieval and resolves them on verification", () => {
    let m = blank();
    m = applyEvent(m, "retrieval.completed", {
      chunks: [{ marker: "c1", chunk_id: "k1", document_id: "d1", filename: "a.md", start_char: 0, end_char: 9 }],
    });
    expect(m.sources.c1.filename).toBe("a.md");
    m = applyEvent(m, "verification.completed", {
      sentences: [
        { idx: 0, citations: [{ marker: "c1", chunk_id: "k1", document_id: "d1", start_char: 5, end_char: 20 }] },
        { idx: 1, citations: [{ marker: "c9", chunk_id: null, document_id: null, start_char: null, end_char: null }] },
      ],
    });
    expect(m.status).toBe("completed");
    expect(m.sources.c1).toMatchObject({ filename: "a.md", start_char: 5, end_char: 20 });
    expect(m.sources.c9.chunk_id).toBeNull();
  });

  it("handles cancelled and failed, keeping partial text", () => {
    const partial = blank({ text: "partial" });
    expect(applyEvent(partial, "generation.cancelled", {})).toMatchObject({ status: "cancelled", text: "partial" });
    const f = applyEvent(partial, "generation.failed", { code: "llm_timeout", message: "slow", retryable: true });
    expect(f).toMatchObject({ status: "failed", text: "partial" });
    expect(f.error).toEqual({ code: "llm_timeout", message: "slow", retryable: true });
  });

  it("knows the terminal events", () => {
    expect(["verification.completed", "generation.cancelled", "generation.failed"].every(isTerminalEvent)).toBe(true);
    expect(isTerminalEvent("message.completed")).toBe(false);
  });
});

describe("fromApiMessage / mergeMessages", () => {
  const api = {
    id: "m2",
    seq: 2,
    role: "assistant" as const,
    content: null,
    created_at: "",
    generation: {
      id: "g1",
      status: "completed" as const,
      text: "Yes [c1].",
      finish_reason: "stop",
      error: null,
      trace_id: "t",
      started_at: "",
      finished_at: "",
      citations: [
        { sentence_idx: 0, sentence_start: 0, sentence_end: 9, marker: "c1", chunk_id: "k", document_id: "d", filename: "f.md", start_char: 1, end_char: 5, verdict: null },
      ],
    },
  };

  it("maps a persisted assistant message", () => {
    const m = fromApiMessage(api);
    expect(m).toMatchObject({ text: "Yes [c1].", status: "completed", generationId: "g1" });
    expect(m.sources.c1.document_id).toBe("d");
  });

  it("carries the server language and omits the key when absent", () => {
    expect(fromApiMessage({ ...api, language: "bn" }).language).toBe("bn");
    expect(fromApiMessage({ ...api, generation: { ...api.generation, language: "en" as const } }).language).toBe("en");
    expect("language" in fromApiMessage(api)).toBe(false);
  });

  it("maps a streaming generation with no text yet", () => {
    const m = fromApiMessage({ ...api, generation: { ...api.generation, status: "streaming", text: null } });
    expect(m).toMatchObject({ text: "", status: "streaming" });
  });

  it("merges by id, server wins, ordered by seq", () => {
    const local = [blank({ id: "u", seq: 1, role: "user", text: "q" }), blank({ id: "m2", seq: 99, text: "live" })];
    const merged = mergeMessages(local, [fromApiMessage(api)]);
    expect(merged.map((m) => [m.id, m.seq, m.text])).toEqual([
      ["u", 1, "q"],
      ["m2", 2, "Yes [c1]."],
    ]);
  });
});

describe("splitCitations", () => {
  it("splits single, adjacent and comma-grouped markers", () => {
    const parts = splitCitations("A [c1][c2] and B [c3, c4].");
    expect(parts).toEqual([
      { kind: "text", text: "A " },
      { kind: "cite", markers: ["c1"], raw: "[c1]" },
      { kind: "cite", markers: ["c2"], raw: "[c2]" },
      { kind: "text", text: " and B " },
      { kind: "cite", markers: ["c3", "c4"], raw: "[c3, c4]" },
      { kind: "text", text: "." },
    ]);
  });
  it("leaves other brackets alone", () => {
    expect(splitCitations("see [1] and [cx]")).toEqual([{ kind: "text", text: "see [1] and [cx]" }]);
  });
});

describe("describeSendError", () => {
  it("maps known codes and falls back", () => {
    expect(describeSendError("collection_not_indexed", "x")).toMatch(/index/i);
    expect(describeSendError("nope", "raw")).toBe("raw");
  });
});

describe("citations markdown and states", () => {
  it("rewrites markers in text nodes only, not in code", () => {
    const tree = {
      type: "root",
      children: [
        {
          type: "paragraph",
          children: [
            { type: "text", value: "A [c1, c2] b" },
            { type: "inlineCode", value: "[c3]" },
          ],
        },
        { type: "code", value: "[c4]" },
      ],
    };
    remarkCitations()(tree);
    const kids = tree.children[0].children as Array<{ type: string; url?: string; value?: string }>;
    expect(kids.filter((k) => k.type === "link").map((k) => k.url)).toEqual(["cite:c1", "cite:c2"]);
    expect(kids.at(-1)).toEqual({ type: "inlineCode", value: "[c3]" });
    expect(tree.children[1]).toEqual({ type: "code", value: "[c4]" });
  });
  it("keeps the old object when a refetched message is unchanged", () => {
    const a = blank({ id: "x", seq: 1, status: "completed", text: "hi" });
    const merged = mergeMessages([a], [{ ...a, sources: {} }]);
    expect(merged[0]).toBe(a);
  });
  it("detects abstain answers", () => {
    const base = { role: "assistant" as const, text: "x", finishReason: null };
    expect(isAbstain({ ...base, finishReason: "no_context" })).toBe(true);
    expect(isAbstain({ ...base, text: "I could not find this in your documents." })).toBe(true);
    expect(isAbstain({ ...base, text: "আপনার নথিগুলোতে এর উত্তর পাওয়া যায়নি।" })).toBe(true);
    expect(isAbstain({ ...base, text: "আপনার নথিগুলোতে এর উত্তর পাওয়া যায়নি। আরও" })).toBe(false);
    expect(isAbstain(base)).toBe(false);
  });
  // Same table as backend tests/unit/core/test_language.py::ABSTAIN_CASES
  const EN = "I could not find this in your documents.";
  const BN = "আপনার নথিগুলোতে এর উত্তর পাওয়া যায়নি।";
  const cases: [string, boolean][] = [
    [EN, true],
    [`"${EN}"`, true],
    [EN.replace(/\.$/, ""), true],
    [EN.toLowerCase(), true],
    [`${EN} [c1]`, true],
    [`${EN}[c1][c2]`, true],
    [`\u201c${BN}\u201d`, true],
    [`\u00ab${BN}\u00bb`, true],
    [`'${EN}'`, true],
    [BN.replace(/\u0964$/, ""), true],
    [`${BN} [c1]`, true],
    [`${EN} Also this.`, false],
    [`Note. ${BN}`, false],
    [`${EN} ${BN}`, false],
    ["", false],
  ];
  it.each(cases)("abstain table %j", (text, want) => {
    expect(isAbstain({ role: "assistant", text, finishReason: null })).toBe(want);
  });
});

describe("verifier flags", () => {
  const sentences = [
    { idx: 0, start: 0, end: 10, verdict: "supported", citations: [] },
    { idx: 1, start: 11, end: 20, verdict: "misattributed", citations: [] },
    { idx: 2, start: 21, end: 30, verdict: "uncited", citations: [] },
    { idx: 3, start: 31, end: 40, verdict: "unsupported", citations: [] },
    { idx: 4, start: 41, end: 50, verdict: null, citations: [] },
  ];

  it("flags every verdict but supported (and null) from verification.completed", () => {
    const m = applyEvent(blank({ text: "x" }), "verification.completed", { sentences });
    expect(m.unsupported).toEqual([
      { start: 11, end: 20, verdict: "misattributed" },
      { start: 21, end: 30, verdict: "uncited" },
      { start: 31, end: 40, verdict: "unsupported" },
    ]);
    expect(m.status).toBe("completed");
  });

  it("restores flags from persisted citation verdicts, ignoring sentinel rows as sources", () => {
    const cite = (idx: number, start: number, end: number, marker: string, verdict: string) => ({
      sentence_idx: idx, sentence_start: start, sentence_end: end, marker, chunk_id: null,
      document_id: null, filename: null, start_char: null, end_char: null, verdict,
    });
    const m = fromApiMessage({
      id: "m", seq: 2, role: "assistant", content: null, created_at: "t",
      generation: {
        id: "g", status: "completed", text: "A [c1]. B.", finish_reason: "stop", error: null,
        trace_id: null, started_at: "t", finished_at: "t",
        citations: [cite(0, 0, 7, "c1", "supported"), cite(1, 8, 10, "", "uncited")],
      },
    });
    expect(m.unsupported).toEqual([{ start: 8, end: 10, verdict: "uncited" }]);
    expect(Object.keys(m.sources)).toEqual(["c1"]);
  });
});

describe("stored failure codes", () => {
  const stored = (error: string) =>
    fromApiMessage({
      id: "m", seq: 2, role: "assistant", content: null, created_at: "", generation_count: 1,
      generation: { id: "g", status: "failed", text: "", error },
    } as unknown as Parameters<typeof fromApiMessage>[0]).error;

  it("shows a readable message instead of the code after a reload", () => {
    expect(stored("llm_timeout")).toEqual({
      code: "llm_timeout",
      message: "The model took too long to answer.",
      retryable: true,
    });
  });

  it("keeps unknown text as it is", () => {
    expect(stored("toString")).toEqual({ code: "error", message: "toString", retryable: false });
  });
});
