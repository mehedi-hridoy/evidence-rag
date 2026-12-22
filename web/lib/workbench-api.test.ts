import { afterEach, describe, expect, it, vi } from "vitest";
import comparison from "./fixtures/workbench/comparison.json";
import configs from "./fixtures/workbench/configs.json";
import runDetail from "./fixtures/workbench/run-detail.json";
import runItems from "./fixtures/workbench/run-items.json";
import runs from "./fixtures/workbench/runs.json";
import traceChat from "./fixtures/workbench/trace-chat.json";
import {
  ApiError,
  createPipelineConfig,
  getComparison,
  getRun,
  getRunItems,
  getTrace,
  listPipelineConfigs,
  listRuns,
  promoteTrace,
} from "./workbench-api";

afterEach(() => vi.unstubAllGlobals());

const jsonRes = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

function stub(handler: (url: string, init?: RequestInit) => Response) {
  const calls: Array<{ url: string; init?: RequestInit }> = [];
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    return handler(url, init);
  });
  return calls;
}

describe("workbench fetchers", () => {
  it("parse fixtures and build query strings", async () => {
    const calls = stub((url) => {
      if (url.includes("/comparisons")) return jsonRes(comparison);
      if (url.includes("/items")) return jsonRes(runItems);
      if (url.includes("/pipeline-configs")) return jsonRes(configs);
      if (url.includes("/traces/")) return jsonRes(traceChat);
      if (url.includes("/runs/")) return jsonRes(runDetail);
      return jsonRes(runs);
    });
    expect((await listRuns()).items).toHaveLength(2);
    expect((await getRun("r1", { budget: 500, theta: 0.3 })).by_type[0].type).toBe("direct");
    expect((await getRunItems("r1")).items[0].values.recall_at_budget).toBe(1.0);
    expect((await getComparison("a", "b", { metric: "hit_at_budget" })).verdict).toBe("no_detectable_difference");
    expect((await getTrace("t1")).origin).toBe("chat");
    expect((await listPipelineConfigs()).items[1].name).toBe("hybrid-60");
    expect(calls[1].url).toMatch(/\/api\/v1\/runs\/r1\?budget=500&theta=0\.3$/);
    expect(calls[3].url).toMatch(/\/comparisons\?a=a&b=b&metric=hit_at_budget$/);
  });

  it("POSTs configs as JSON and promotes without a body", async () => {
    const calls = stub(() => jsonRes({}, 201));
    await createPipelineConfig("x", { retriever: "bm25" });
    await promoteTrace("t1");
    expect(JSON.parse(calls[0].init?.body as string)).toEqual({ name: "x", body: { retriever: "bm25" } });
    expect(calls[1].init).toEqual({ method: "POST" });
    expect(calls[1].url).toMatch(/\/traces\/t1\/promote$/);
  });

  it("reports whether promote created the draft (201) or found it (200)", async () => {
    stub(() => jsonRes({ id: "d1" }, 201));
    expect((await promoteTrace("t1")).created).toBe(true);
    stub(() => jsonRes({ id: "d1" }, 200));
    expect((await promoteTrace("t1")).created).toBe(false);
  });

  it.each([
    [409, "runs_not_comparable"],
    [422, "nothing_to_compare"],
    [404, "trace_not_found"],
    [422, "trace_not_promotable"],
  ])("surfaces envelope %s %s as ApiError", async (status, code) => {
    stub(() => jsonRes({ error: { code, message: "nope", retryable: false } }, status));
    const err = await getComparison("a", "b").catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(status);
    expect(err.code).toBe(code);
    expect(err.message).toBe("nope");
  });

  it("maps non-envelope failures and network errors", async () => {
    stub(() => new Response("<html>", { status: 502 }));
    expect(await getRun("r").catch((e) => e)).toMatchObject({ code: "http_error", status: 502 });
    vi.stubGlobal("fetch", async () => {
      throw new TypeError("fail");
    });
    expect(await getRun("r").catch((e) => e)).toMatchObject({ code: "network_error", retryable: true });
  });
});
