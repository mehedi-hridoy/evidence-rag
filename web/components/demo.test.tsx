// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Collection } from "@/lib/api";

const nav = vi.hoisted(() => ({ path: "/chat/new", replace: vi.fn() }));
vi.mock("next/navigation", () => ({
  usePathname: () => nav.path,
  useRouter: () => ({ replace: nav.replace, push: vi.fn() }),
}));
const api = vi.hoisted(() => ({
  listCollections: vi.fn(),
  listDocuments: vi.fn(),
  listConversations: vi.fn(),
}));
vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  ...api,
}));

import { getVisitor, setDemoMode } from "@/lib/visitor";
import { AppSidebar } from "./app-sidebar";
import { CollectionsManager } from "./collections-manager";
import { DemoGate, MODE_KEY, waitingText } from "./demo-gate";

const health = vi.fn();
const answer = (demo?: boolean, status = 200) =>
  new Response(JSON.stringify(demo === undefined ? { status: "ok" } : { status: "ok", demo }), { status });

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  vi.stubGlobal("fetch", health);
  nav.path = "/chat/new";
  api.listConversations.mockResolvedValue({ items: [], next_cursor: null });
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.resetAllMocks();
  window.localStorage.clear();
  setDemoMode(false);
});

const wrap = (node: React.ReactNode) =>
  render(<QueryClientProvider client={new QueryClient()}>{node}</QueryClientProvider>);
const gate = () =>
  wrap(
    <DemoGate>
      <p>the app</p>
      <AppSidebar selectedId={null} onNavigate={() => {}} onSearch={() => {}} onCollapse={() => {}} />
    </DemoGate>,
  );
const button = () => screen.findByRole("button", { name: "Try the demo" });

describe("demo gate", () => {
  it("shows the app unchanged when the server is not a demo, and makes no secret", async () => {
    health.mockResolvedValue(answer());
    gate();
    expect(await screen.findByText("the app")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Test results" })).toBeTruthy();
    expect(getVisitor()).toBeNull();
    expect(window.localStorage.getItem(MODE_KEY)).toBe("normal");
  });

  it("does not wait for the server once it is known to be a normal one", async () => {
    window.localStorage.setItem(MODE_KEY, "normal");
    health.mockReturnValue(new Promise(() => {}));
    gate();
    expect(await screen.findByText("the app")).toBeTruthy();
  });

  it("welcomes a new visitor, and one click opens a chat", async () => {
    nav.path = "/collections";
    health.mockResolvedValue(answer(true));
    gate();
    const go = await button();
    expect(screen.queryByText("the app")).toBeNull();
    expect(getVisitor()).toBeNull();
    fireEvent.click(go);
    expect(getVisitor()).toMatch(/^[0-9a-f]{64}$/);
    expect(nav.replace).toHaveBeenCalledWith("/chat/new");
    expect(screen.getByText("the app")).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Test results" })).toBeNull();
  });

  it("lets a returning visitor straight in", async () => {
    window.localStorage.setItem("evidencerag.visitor", "a".repeat(64));
    health.mockResolvedValue(answer(true));
    gate();
    expect(await screen.findByText("the app")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Try the demo" })).toBeNull();
  });

  it("only calls a server asleep when it is not on this computer", () => {
    expect(waitingText("https://api.example.com")).toBe("Waking up the server. This can take a minute.");
    expect(waitingText("http://127.0.0.1:8000")).toMatch(/Can't reach the server/);
    expect(waitingText("https://localhost.example.com")).toMatch(/Waking/);
  });

  it("says that it is waiting for the server and keeps trying", async () => {
    health
      .mockRejectedValueOnce(new TypeError("offline"))
      .mockResolvedValueOnce(new Response("starting", { status: 502 }))
      .mockResolvedValue(answer(true));
    gate();
    expect(await screen.findByText(/This page keeps trying/)).toBeTruthy();
    await act(() => vi.advanceTimersByTimeAsync(7000));
    expect(await button()).toBeTruthy();
    expect(health).toHaveBeenCalledTimes(3);
  });

  it.each(["/workbench/results", "/workbench/runs/r1", "/workbench/compare", "/workbench/traces/t"])(
    "closes %s",
    async (path) => {
      nav.path = path;
      health.mockResolvedValue(answer(true));
      gate();
      expect(await screen.findByRole("heading", { name: "Not part of the demo" })).toBeTruthy();
      expect(screen.getByRole("link", { name: "Back to the chat" }).getAttribute("href")).toBe("/chat/new");
      expect(screen.queryByText("the app")).toBeNull();
    },
  );
});

const base = { created_at: "", document_count: 1, active_build_id: "b", test_data: false };
const collections: Collection[] = [
  { ...base, id: "s", name: "Handbook", sample: true },
  { ...base, id: "m", name: "Mine", sample: false },
];

describe("samples on the Documents page", () => {
  beforeEach(() => {
    api.listCollections.mockResolvedValue({ items: collections, next_cursor: null });
    api.listDocuments.mockResolvedValue({ items: [{ id: "d", filename: "leave.md" }] });
  });

  it("labels a sample and offers no change to it", async () => {
    wrap(<CollectionsManager selectedId="s" onSelect={() => {}} />);
    expect(await screen.findByText("leave.md")).toBeTruthy();
    expect(screen.getByText("Sample")).toBeTruthy();
    for (const name of ["Rename Handbook", "Delete Handbook", "Delete leave.md"]) {
      expect(screen.queryByRole("button", { name })).toBeNull();
    }
    expect(screen.queryByRole("button", { name: /Upload|index/i })).toBeNull();
    expect(screen.getByRole("link", { name: "Ask" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Rename Mine" })).toBeTruthy();
  });
});
