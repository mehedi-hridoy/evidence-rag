// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { listCollections, streamGeneration, uploadDocuments } from "./api";
import { setAccessKey, UNAUTHORIZED_EVENT } from "./access-key";
import { createVisitor, getVisitor, setDemoMode } from "./visitor";
import { getEvaluationSummary } from "./workbench-api";

afterEach(() => {
  setDemoMode(false);
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  window.localStorage.clear();
});

type Call = { url: string; headers: Record<string, string> };
function stub(status = 200, body: unknown = { items: [] }) {
  const calls: Call[] = [];
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    calls.push({ url, headers: (init?.headers ?? {}) as Record<string, string> });
    return url.endsWith("/events") && status === 200
      ? new Response("", { status })
      : new Response(JSON.stringify(body), { status });
  });
  return calls;
}
const everyKind = async () => {
  await listCollections();
  await uploadDocuments("c1", [new File(["a"], "a.txt")]);
  await getEvaluationSummary(2000);
  await streamGeneration("g1", () => {}, new AbortController().signal);
};

describe("visitor secret", () => {
  it("is 64 lowercase hex characters, made once", () => {
    const first = createVisitor();
    expect(first).toMatch(/^[0-9a-f]{64}$/);
    expect(createVisitor()).toBe(first);
    expect(getVisitor()).toBe(first);
  });

  it("goes with reads, uploads, workbench calls and event streams, never in the address", async () => {
    setDemoMode(true);
    const secret = createVisitor();
    setAccessKey("k".repeat(16));
    const calls = stub();
    await everyKind();
    expect(calls).toHaveLength(4);
    for (const c of calls) {
      expect(c.headers["X-Visitor"]).toBe(secret);
      expect(c.headers.Authorization).toBe(`Bearer ${"k".repeat(16)}`);
      expect(c.url).not.toContain(secret);
    }
  });

  it("is not sent when the demo is off", async () => {
    createVisitor();
    const calls = stub();
    await everyKind();
    expect(calls.every((c) => !("X-Visitor" in c.headers))).toBe(true);
  });

  it("does not ask for an access key on visitor_required", async () => {
    stub(401, { error: { code: "visitor_required", message: "no", retryable: false } });
    const asked = vi.fn();
    window.addEventListener(UNAUTHORIZED_EVENT, asked);
    await expect(listCollections()).rejects.toMatchObject({ code: "visitor_required" });
    await expect(getEvaluationSummary(1)).rejects.toThrow();
    await expect(streamGeneration("g", () => {}, new AbortController().signal)).rejects.toThrow();
    expect(asked).not.toHaveBeenCalled();
    window.removeEventListener(UNAUTHORIZED_EVENT, asked);
  });

  it("stays in memory when storage is blocked", async () => {
    vi.resetModules();
    const fresh = await import("./visitor");
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    const secret = fresh.createVisitor();
    expect(fresh.getVisitor()).toBe(secret);
  });
});
