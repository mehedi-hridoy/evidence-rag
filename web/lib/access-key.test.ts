// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { listCollections, streamGeneration } from "./api";
import { setAccessKey, UNAUTHORIZED_EVENT } from "./access-key";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  window.localStorage.clear();
});

const jsonRes = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

function stub(status = 200, body: unknown = { items: [], next_cursor: null }) {
  const calls: Array<{ url: string; init?: RequestInit }> = [];
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    return jsonRes(body, status);
  });
  return calls;
}

describe("access key", () => {
  it("sends no Authorization header when no key is set", async () => {
    const calls = stub();
    await listCollections();
    expect(JSON.stringify(calls[0].init ?? {})).not.toContain("Authorization");
  });

  it("sends the key from localStorage as a Bearer header", async () => {
    setAccessKey(" abc ");
    const calls = stub();
    await listCollections();
    expect((calls[0].init?.headers as Record<string, string>).Authorization).toBe("Bearer abc");
  });

  it("prefers NEXT_PUBLIC_ACCESS_KEY", async () => {
    vi.stubEnv("NEXT_PUBLIC_ACCESS_KEY", "envkey");
    setAccessKey("stored");
    const calls = stub();
    await listCollections();
    expect((calls[0].init?.headers as Record<string, string>).Authorization).toBe("Bearer envkey");
  });

  it("sends the Bearer header on the SSE stream and never a query parameter", async () => {
    setAccessKey("k1");
    const calls = stub(200, "");
    await streamGeneration("g1", () => true, new AbortController().signal, null, fetch).catch(
      () => undefined,
    );
    expect(calls[0].url).not.toContain("access_key");
    expect((calls[0].init?.headers as Record<string, string>).Authorization).toBe("Bearer k1");
  });

  it("announces a 401 so the prompt can open", async () => {
    stub(401, { error: { code: "unauthorized", message: "no", retryable: false } });
    const seen = vi.fn();
    window.addEventListener(UNAUTHORIZED_EVENT, seen);
    await expect(listCollections()).rejects.toMatchObject({ status: 401 });
    window.removeEventListener(UNAUTHORIZED_EVENT, seen);
    expect(seen).toHaveBeenCalledTimes(1);
  });
});
