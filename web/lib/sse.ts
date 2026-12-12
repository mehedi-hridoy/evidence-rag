/**
 * Hand-written SSE client over fetch + ReadableStream (PRD §9).
 * Not EventSource: we need custom headers (access key) and our own Last-Event-ID handling.
 */

export interface SseEvent {
  /** `id:` field of this event, or null. */
  id: string | null;
  /** `event:` field, "message" when absent (per the SSE spec). */
  event: string;
  /** `data:` lines joined with "\n". */
  data: string;
  /** Numeric id when `id` is a non-negative integer (the server's seq). */
  seq: number | null;
}

/** Incremental parser: feed arbitrary string chunks, get complete events back. */
export class SseParser {
  private buffer = "";
  private sawCR = false;
  private id: string | null = null;
  private event = "";
  private data: string[] = [];
  private hasData = false;

  feed(chunk: string): SseEvent[] {
    // A "\r\n" split across chunks must not be read as two line breaks.
    if (chunk.length === 0) return [];
    if (this.sawCR && chunk.startsWith("\n")) chunk = chunk.slice(1);
    this.sawCR = chunk.endsWith("\r");
    this.buffer += chunk;
    const out: SseEvent[] = [];
    let start = 0;
    for (let i = 0; i < this.buffer.length; i++) {
      const ch = this.buffer[i];
      if (ch !== "\n" && ch !== "\r") continue;
      const line = this.buffer.slice(start, i);
      if (ch === "\r" && this.buffer[i + 1] === "\n") i++;
      start = i + 1;
      const ev = this.processLine(line);
      if (ev) out.push(ev);
    }
    this.buffer = this.buffer.slice(start);
    return out;
  }

  private processLine(line: string): SseEvent | null {
    if (line === "") return this.dispatch();
    if (line.startsWith(":")) return null; // comment / keep-alive
    const colon = line.indexOf(":");
    let field = line;
    let value = "";
    if (colon !== -1) {
      field = line.slice(0, colon);
      value = line.slice(colon + 1);
      if (value.startsWith(" ")) value = value.slice(1);
    }
    switch (field) {
      case "id":
        if (!value.includes("\0")) this.id = value;
        break;
      case "event":
        this.event = value;
        break;
      case "data":
        this.data.push(value);
        this.hasData = true;
        break;
      default:
        break; // "retry" and unknown fields are ignored
    }
    return null;
  }

  private dispatch(): SseEvent | null {
    const ev: SseEvent = {
      id: this.id,
      event: this.event || "message",
      data: this.data.join("\n"),
      seq: this.id !== null && /^\d+$/.test(this.id) ? Number(this.id) : null,
    };
    const hadData = this.hasData;
    this.id = null;
    this.event = "";
    this.data = [];
    this.hasData = false;
    return hadData ? ev : null;
  }
}

export class SseHttpError extends Error {
  constructor(
    readonly status: number,
    message: string,
    /** Parsed response body, when it was JSON. */
    readonly body?: unknown,
  ) {
    super(message);
  }
}

export interface StreamOptions {
  headers?: Record<string, string>;
  signal?: AbortSignal;
  /** Resume point; sent as Last-Event-ID. */
  lastEventId?: string | null;
  /** Reconnect attempts after a dropped connection (not after a clean end or abort). */
  maxRetries?: number;
  retryDelayMs?: number;
  fetchImpl?: typeof fetch;
  /** Return true to stop reading (e.g. on a terminal event). */
  onEvent: (event: SseEvent) => boolean | void;
}

/**
 * Stream events from `url`. Tracks seq, drops replayed events (seq <= last seen), and on a
 * dropped connection reconnects with Last-Event-ID. Resolves when the server closes the
 * stream cleanly, onEvent returns true, or the signal aborts. HTTP errors throw SseHttpError.
 */
export async function streamSse(url: string, opts: StreamOptions): Promise<void> {
  const doFetch = opts.fetchImpl ?? fetch;
  const maxRetries = opts.maxRetries ?? 3;
  const delay = opts.retryDelayMs ?? 500;
  let lastId = opts.lastEventId ?? null;
  let lastSeq = lastId !== null && /^\d+$/.test(lastId) ? Number(lastId) : -1;
  let attempt = 0;

  for (;;) {
    const parser = new SseParser();
    try {
      const headers: Record<string, string> = { Accept: "text/event-stream", ...opts.headers };
      if (lastId !== null) headers["Last-Event-ID"] = lastId;
      const res = await doFetch(url, { headers, signal: opts.signal });
      if (!res.ok) {
        let body: unknown;
        try {
          body = await res.json();
        } catch {
          /* non-JSON body */
        }
        throw new SseHttpError(res.status, `SSE request failed with ${res.status}`, body);
      }
      if (!res.body) throw new Error("SSE response has no body");
      const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
      for (;;) {
        const { done, value } = await reader.read();
        if (done) return;
        for (const ev of parser.feed(value)) {
          if (ev.seq !== null) {
            if (ev.seq <= lastSeq) continue; // replay overlap after a resume
            lastSeq = ev.seq;
            attempt = 0; // progress made: the retry budget starts over
          }
          if (ev.id !== null) lastId = ev.id;
          if (opts.onEvent(ev) === true) {
            await reader.cancel();
            return;
          }
        }
      }
    } catch (err) {
      if (opts.signal?.aborted) return;
      if (err instanceof SseHttpError || attempt >= maxRetries) throw err;
      attempt++;
      await sleep(delay * attempt, opts.signal);
      if (opts.signal?.aborted) return;
    }
  }
}

/** Resolves after `ms`, or immediately when the signal aborts. */
function sleep(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    if (signal?.aborted) return resolve();
    const done = () => {
      clearTimeout(timer);
      signal?.removeEventListener("abort", done);
      resolve();
    };
    const timer = setTimeout(done, ms);
    signal?.addEventListener("abort", done);
  });
}
