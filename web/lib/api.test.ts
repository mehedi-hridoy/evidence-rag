import { afterEach, describe, expect, it, vi } from "vitest";
import {
  ApiError,
  getPassage,
  listMessages,
  listIndexBuilds,
  sendMessage,
  startIndexBuild,
  streamGeneration,
} from "./api";
import { applyEvent, isTerminalEvent, type ChatMessage } from "./chat-model";

afterEach(() => vi.unstubAllGlobals());

const jsonRes = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

function stubFetch(handler: (url: string, init?: RequestInit) => Response) {
  const calls: Array<{ url: string; init?: RequestInit }> = [];
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    return handler(url, init);
  });
  return calls;
}

describe("chat REST client", () => {
  it("sends an Idempotency-Key and the content", async () => {
    const calls = stubFetch(() => jsonRes({ assistant_message_id: "a", generation_id: "g" }, 202));
    await sendMessage("c1", "hello", "key-1");
    expect(calls[0].url).toMatch(/\/api\/v1\/conversations\/c1\/messages$/);
    expect((calls[0].init?.headers as Record<string, string>)["Idempotency-Key"]).toBe("key-1");
    expect(JSON.parse(calls[0].init?.body as string)).toEqual({ content: "hello" });
  });

  it("surfaces the error envelope as ApiError (409 generation_in_progress)", async () => {
    stubFetch(() =>
      jsonRes({ error: { code: "generation_in_progress", message: "busy", retryable: true } }, 409),
    );
    const err = await sendMessage("c1", "x", "k").catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({ status: 409, code: "generation_in_progress", retryable: true });
  });

  it("builds query strings for messages and passages", async () => {
    const calls = stubFetch(() => jsonRes({ items: [], next_before_seq: null }));
    await listMessages("c1", 12, 20);
    await getPassage("d1", 5, 9);
    expect(calls[0].url).toContain("/conversations/c1/messages?limit=20&before_seq=12");
    expect(calls[1].url).toContain("/documents/d1/passages?start=5&end=9&context=200");
  });
});

describe("index builds", () => {
  it("POSTs and lists newest first", async () => {
    const calls = stubFetch((_u, init) =>
      init?.method === "POST"
        ? jsonRes({ id: "b1", status: "building", active: false, created_at: "t", finished_at: null }, 202)
        : jsonRes({ items: [{ id: "b1", status: "ready", active: true, created_at: "t", finished_at: "u" }] }),
    );
    expect((await startIndexBuild("c")).status).toBe("building");
    expect((await listIndexBuilds("c"))[0].active).toBe(true);
    expect(calls[0].url).toMatch(/collections\/c\/index-builds$/);
  });
});

describe("generation stream end to end (fake backend)", () => {
  const wire = (seq: number, type: string, data: object) =>
    `id: ${seq}\nevent: ${type}\ndata: ${JSON.stringify({ seq, ...data })}\n\n`;

  function sseBody(chunks: string[], fail = false): Response {
    const enc = new TextEncoder();
    return new Response(
      new ReadableStream<Uint8Array>({
        pull(c) {
          const n = chunks.shift();
          if (n !== undefined) c.enqueue(enc.encode(n));
          else if (fail) c.error(new Error("drop"));
          else c.close();
        },
      }),
    );
  }

  it("rebuilds the message across a dropped connection with Last-Event-ID", async () => {
    const seen: Array<Record<string, string>> = [];
    const responses = [
      sseBody(
        [
          wire(1, "generation.started", { generation_id: "g", message_id: "m" }),
          wire(2, "retrieval.completed", {
            chunks: [{ marker: "c1", chunk_id: "k", document_id: "d", filename: "a.md", start_char: 0, end_char: 4 }],
          }),
          wire(3, "message.delta", { text: "Hi " }),
        ],
        true,
      ),
      sseBody([
        wire(3, "message.delta", { text: "Hi " }), // replay overlap, must be dropped
        wire(4, "message.delta", { text: "[c1]." }),
        "event: heartbeat\ndata: {}\n\n",
        wire(5, "message.completed", { finish_reason: "stop" }),
        wire(6, "verification.completed", { sentences: [] }),
        wire(7, "message.delta", { text: "never read" }),
      ]),
    ];
    const fetchImpl = (async (_u: string, init?: RequestInit) => {
      seen.push(init?.headers as Record<string, string>);
      return responses.shift()!;
    }) as unknown as typeof fetch;

    let m: ChatMessage = {
      id: "m", seq: 2, role: "assistant", text: "", status: "streaming", generationId: "g",
      sources: {}, error: null, finishReason: null, traceId: null, unsupported: [],
    };
    await streamGeneration(
      "g",
      (e) => {
        m = applyEvent(m, e.event, JSON.parse(e.data));
        return isTerminalEvent(e.event);
      },
      new AbortController().signal,
      null,
      fetchImpl,
    );
    expect(m.text).toBe("Hi [c1].");
    expect(m.status).toBe("completed");
    expect(m.sources.c1.filename).toBe("a.md");
    expect(seen[1]["Last-Event-ID"]).toBe("3");
  });

  it("parses the error envelope of a failed stream request", async () => {
    const fetchImpl = (async () =>
      jsonRes({ error: { code: "generation_not_live", message: "gone", retryable: false } }, 409)) as unknown as typeof fetch;
    const err = await streamGeneration("g", () => {}, new AbortController().signal, null, fetchImpl).catch((e) => e);
    expect(err).toMatchObject({ status: 409, code: "generation_not_live" });
  });

  it("maps a 404 to ApiError", async () => {
    const fetchImpl = (async () => new Response("", { status: 404 })) as unknown as typeof fetch;
    const err = await streamGeneration("g", () => {}, new AbortController().signal, null, fetchImpl).catch((e) => e);
    expect(err).toMatchObject({ status: 404 });
  });
});
