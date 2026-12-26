import { describe, expect, it } from "vitest";
import { SseParser, streamSse, SseHttpError } from "./sse";

describe("SseParser", () => {
  it("parses id, event and data", () => {
    const p = new SseParser();
    const evs = p.feed("id: 3\nevent: token\ndata: {\"t\":\"hi\"}\n\n");
    expect(evs).toEqual([{ id: "3", event: "token", data: '{"t":"hi"}', seq: 3 }]);
  });

  it("defaults event to message and joins multi-line data", () => {
    const evs = new SseParser().feed("data: a\ndata: b\n\n");
    expect(evs[0]).toMatchObject({ event: "message", data: "a\nb", id: null, seq: null });
  });

  it("handles events split across arbitrary chunks", () => {
    const p = new SseParser();
    const raw = "id: 1\nevent: x\ndata: hello\n\nid: 2\ndata: world\n\n";
    const out = [];
    for (const ch of raw) out.push(...p.feed(ch));
    expect(out.map((e) => [e.seq, e.data])).toEqual([
      [1, "hello"],
      [2, "world"],
    ]);
  });

  it("handles CRLF, including a CRLF split across chunks", () => {
    const p = new SseParser();
    const a = p.feed("id: 1\r");
    const b = p.feed("\ndata: x\r\n\r");
    const c = p.feed("\n");
    expect([...a, ...b, ...c]).toHaveLength(1);
    expect([...a, ...b, ...c][0]).toMatchObject({ seq: 1, data: "x" });
  });

  it("handles CR, LF, LF split across three reads as one event", () => {
    const p = new SseParser();
    const evs = [...p.feed("data: a\r"), ...p.feed("\n"), ...p.feed("\n")];
    expect(evs).toHaveLength(1);
    expect(evs[0].data).toBe("a");
  });

  it("ignores comments, unknown fields and events without data", () => {
    const evs = new SseParser().feed(": keepalive\nretry: 100\n\nid: 5\n\ndata: ok\n\n");
    expect(evs).toHaveLength(1);
    expect(evs[0].data).toBe("ok");
  });

  it("strips only one leading space and allows empty data", () => {
    const evs = new SseParser().feed("data:  two\n\ndata\n\n");
    expect(evs.map((e) => e.data)).toEqual([" two", ""]);
  });

  it("does not leak the id into the next event", () => {
    const evs = new SseParser().feed("id: 1\ndata: a\n\ndata: b\n\n");
    expect(evs[1].id).toBeNull();
  });
});

function sseResponse(chunks: string[], fail = false): Response {
  const enc = new TextEncoder();
  const stream = new ReadableStream<Uint8Array>({
    pull(c) {
      const next = chunks.shift();
      if (next !== undefined) c.enqueue(enc.encode(next));
      else if (fail) c.error(new Error("connection dropped"));
      else c.close();
    },
  });
  return new Response(stream, { status: 200 });
}

describe("streamSse", () => {
  it("resumes with Last-Event-ID after a drop and skips replayed seqs", async () => {
    const calls: Array<Record<string, string>> = [];
    const responses = [
      sseResponse(["id: 1\ndata: a\n\nid: 2\ndata: b\n\n"], true),
      sseResponse(["id: 2\ndata: b\n\nid: 3\ndata: c\n\n"]),
    ];
    const fetchImpl = (async (_u: string, init?: RequestInit) => {
      calls.push(init?.headers as Record<string, string>);
      return responses.shift()!;
    }) as unknown as typeof fetch;
    const seen: string[] = [];
    await streamSse("http://x/events", {
      fetchImpl,
      retryDelayMs: 1,
      onEvent: (e) => void seen.push(e.data),
    });
    expect(seen).toEqual(["a", "b", "c"]);
    expect(calls[0]["Last-Event-ID"]).toBeUndefined();
    expect(calls[1]["Last-Event-ID"]).toBe("2");
  });

  it("sends an initial Last-Event-ID and stops when onEvent returns true", async () => {
    let sent: Record<string, string> = {};
    const fetchImpl = (async (_u: string, init?: RequestInit) => {
      sent = init?.headers as Record<string, string>;
      return sseResponse(["id: 8\ndata: a\n\nid: 9\ndata: b\n\n"]);
    }) as unknown as typeof fetch;
    const seen: string[] = [];
    await streamSse("http://x", {
      fetchImpl,
      lastEventId: "7",
      onEvent: (e) => {
        seen.push(e.data);
        return true;
      },
    });
    expect(sent["Last-Event-ID"]).toBe("7");
    expect(seen).toEqual(["a"]);
  });

  it("throws SseHttpError without retrying on a 404", async () => {
    let n = 0;
    const fetchImpl = (async () => {
      n++;
      return new Response("nope", { status: 404 });
    }) as unknown as typeof fetch;
    await expect(streamSse("http://x", { fetchImpl, onEvent: () => {} })).rejects.toBeInstanceOf(
      SseHttpError,
    );
    expect(n).toBe(1);
  });

  it("aborts promptly during the retry backoff", async () => {
    const ctrl = new AbortController();
    const fetchImpl = (async () => {
      throw new Error("down");
    }) as unknown as typeof fetch;
    const t0 = Date.now();
    const p = streamSse("http://x", { fetchImpl, retryDelayMs: 10_000, signal: ctrl.signal, onEvent: () => {} });
    setTimeout(() => ctrl.abort(), 20);
    await p;
    expect(Date.now() - t0).toBeLessThan(2000);
  });
});
