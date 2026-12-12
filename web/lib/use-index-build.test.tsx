// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useIndexBuild } from "./use-index-build";

afterEach(() => vi.unstubAllGlobals());

const build = (status: string) => ({ id: "b1", status, active: status === "ready" });
const res = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

function wrapper({ children }: { children: ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
}

describe("useIndexBuild", () => {
  it("polls until the build is ready, then stops", async () => {
    const seq = ["building", "building", "ready"];
    let n = 0;
    const fetchMock = vi.fn<(url: string) => Promise<Response>>(async () => res(build(seq[Math.min(n++, seq.length - 1)])));
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useIndexBuild("b1", 10), { wrapper });
    await waitFor(() => expect(result.current.data?.status).toBe("ready"));
    expect(String(fetchMock.mock.calls[0][0])).toMatch(/\/api\/v1\/index-builds\/b1$/);
    const calls = fetchMock.mock.calls.length;
    await new Promise((r) => setTimeout(r, 60));
    expect(fetchMock.mock.calls.length).toBe(calls);
    expect(calls).toBe(3);
  });

  it("stops polling on failed", async () => {
    const fetchMock = vi.fn<(url: string) => Promise<Response>>(async () => res(build("failed")));
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useIndexBuild("b1", 10), { wrapper });
    await waitFor(() => expect(result.current.data?.status).toBe("failed"));
    await new Promise((r) => setTimeout(r, 60));
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("stops on a 404 and does nothing without an id", async () => {
    const fetchMock = vi.fn(async () =>
      res({ error: { code: "not_found", message: "gone", retryable: false } }, 404),
    );
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useIndexBuild("b1", 10), { wrapper });
    await waitFor(() => expect(result.current.isError).toBe(true));
    await new Promise((r) => setTimeout(r, 60));
    expect(fetchMock).toHaveBeenCalledTimes(1);
    fetchMock.mockClear();
    renderHook(() => useIndexBuild(null, 10), { wrapper });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("keeps polling through a transient 429 and reaches ready", async () => {
    let n = 0;
    const fetchMock = vi.fn<(url: string) => Promise<Response>>(async () => {
      n += 1;
      if (n === 2) return res({ error: { code: "rate_limited", message: "slow down", retryable: true } }, 429);
      return res(build(n >= 4 ? "ready" : "building"));
    });
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useIndexBuild("b1", 5), { wrapper });
    await waitFor(() => expect(result.current.data?.status).toBe("ready"), { timeout: 2000 });
    expect(result.current.isError).toBe(false);
  });
});
