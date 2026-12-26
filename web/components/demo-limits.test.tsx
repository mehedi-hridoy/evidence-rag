// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Collection } from "@/lib/api";

vi.mock("next/navigation", () => ({
  usePathname: () => "/chat/new",
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));

import { checkFiles } from "@/lib/files";
import { COLLECTION_KEY } from "@/lib/use-stored";
import { createVisitor, getVisitor, setDemoMode } from "@/lib/visitor";
import { ChatPanel, type ChatPanelProps } from "./chat-panel";
import { CollectionsManager } from "./collections-manager";
import { DemoContext, DemoGate } from "./demo-gate";
import { AppSidebar } from "./app-sidebar";

const LIMIT = "You have used today's 20 questions. You can ask again in 5 hours.";
const LONG = "This file is too long for the demo (about 18 pages at most).";
const handbook: Collection = { id: "c1", name: "Handbook", created_at: "", document_count: 0, active_build_id: "b", test_data: false };

/** The server: answers by method and path; unlisted requests get an empty list. */
let routes: Record<string, () => Response>;
let calls: Array<{ key: string; init?: RequestInit }>;
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const refuse = (status: number, code: string, message: string) => () =>
  new Response(JSON.stringify({ error: { code, message, retryable: false } }), {
    status,
    headers: { "Retry-After": "1" },
  });
const made = (key: string) => calls.filter((c) => c.key === key);
const names = (key: string) =>
  made(key).map((c) => (c.init!.body as FormData).getAll("files").map((f) => (f as File).name));

beforeEach(() => {
  calls = [];
  routes = {
    "GET /collections": () => json({ items: [handbook], next_cursor: null }),
    "GET /health": () => json({ status: "ok", demo: true }),
  };
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${new URL(url).pathname.replace("/api/v1", "")}`;
    calls.push({ key, init });
    return routes[key]?.() ?? json({ items: [], next_cursor: null });
  });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.localStorage.clear();
  setDemoMode(false);
});

function show(node: React.ReactNode, demo: boolean) {
  setDemoMode(demo);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <DemoContext.Provider value={demo ? () => {} : null}>{node}</DemoContext.Provider>
    </QueryClientProvider>,
  );
}
const panel = (over: Partial<ChatPanelProps> = {}) => (
  <ChatPanel
    collectionId="c1"
    conversationId={null}
    indexed
    active={null}
    onCreated={() => {}}
    onOpenSource={() => {}}
    onReload={() => {}}
    newChat={{ collections: [handbook], selectedId: "c1", chosen: true, onSelect: () => {} }}
    {...over}
  />
);
const box = () => screen.getByRole("textbox", { name: "Ask a question" }) as HTMLTextAreaElement;
const ask = (q: string) => {
  fireEvent.change(box(), { target: { value: q } });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
};
const attach = (...files: File[]) =>
  fireEvent.change(screen.getByTestId("attach-input"), { target: { files } });
const file = (name: string, size = 4) => new File([new Uint8Array(size)], name);
const note = () => screen.queryByText(/sent to Google/);

describe("a refusal of the demo", () => {
  it.each([
    ["POST /conversations", "new chat"],
    ["POST /conversations/v/messages", "message"],
  ])("shows the message and keeps the question (%s)", async (route) => {
    routes["POST /conversations"] = () => json({ id: "v" });
    routes[route] = refuse(429, "daily_limit", LIMIT);
    show(panel(), true);
    ask("What is the leave policy?");
    expect((await screen.findByRole("alert")).textContent).toBe(LIMIT);
    expect(box().value).toBe("What is the leave policy?");
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
    expect(made(route)).toHaveLength(1);
  });

  it("shows it for a regenerated answer, with no retry", async () => {
    const answer = {
      id: "a", seq: 2, role: "assistant", content: null, created_at: "",
      generation: { id: "g", status: "completed", text: "Hi.", finish_reason: null, error: null, trace_id: null, started_at: "", finished_at: null, citations: [] },
    };
    routes["GET /conversations/v/messages"] = () => json({ items: [answer], next_before_seq: null });
    routes["POST /messages/a/regenerate"] = refuse(429, "daily_limit", LIMIT);
    show(panel({ conversationId: "v", newChat: undefined }), true);
    fireEvent.click(await screen.findByRole("button", { name: "Regenerate" }));
    expect((await screen.findByRole("alert")).textContent).toBe(LIMIT);
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
  });

  it("uploads one file per request, names the one refused and does not try it again", async () => {
    let n = 0;
    routes["POST /collections/c1/documents"] = () =>
      n++ === 0 ? json({ documents: [{ status: "created" }] }) : refuse(413, "too_long_for_demo", LONG)();
    show(panel(), true);
    attach(file("a.md"), file("b.md"));
    ask("Why?");
    expect((await screen.findByRole("alert")).textContent).toBe(`b.md: ${LONG}`);
    expect(names("POST /collections/c1/documents")).toEqual([["a.md"], ["b.md"]]);
    expect(box().value).toBe("Why?");
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
  });

  it("does not wait and repeat an upload over the daily limit", async () => {
    routes["POST /collections/c1/documents"] = refuse(429, "daily_limit", LIMIT);
    show(panel(), true);
    attach(file("a.md"));
    ask("Why?");
    expect((await screen.findByRole("alert")).textContent).toBe(`a.md: ${LIMIT}`);
    await new Promise((r) => setTimeout(r, 1200)); // past Retry-After
    expect(made("POST /collections/c1/documents")).toHaveLength(1);
  });

  it.each([
    ["daily_limit", LIMIT, false],
    ["failed", "Building failed.", true],
  ])("shows the message of a build that ended %s", async (code, message, retry) => {
    routes["POST /collections/c1/documents"] = () => json({ documents: [{ status: "created" }] });
    routes["POST /collections/c1/index-builds"] = () =>
      json({ id: "i", status: "failed", error: message, error_code: code });
    show(panel(), true);
    attach(file("a.md"));
    ask("Why?");
    expect((await screen.findByRole("alert")).textContent).toContain(message);
    expect(screen.queryByRole("button", { name: "Retry" }) !== null).toBe(retry);
  });

  it("works with a shorter file after a refused one, in the same new chat", async () => {
    let rows = [handbook];
    let n = 0;
    let finishDelete = () => {};
    const create = () => {
      const c = { ...handbook, id: `n${++n}`, name: "notes", active_build_id: null };
      rows = [...rows, c];
      return json(c);
    };
    routes["GET /collections"] = () => json({ items: rows, next_cursor: null });
    routes["POST /collections"] = create;
    routes["POST /collections/n1/documents"] = refuse(413, "too_long_for_demo", LONG);
    routes["POST /collections/n2/documents"] = () => json({ documents: [{ status: "created" }] });
    routes["POST /collections/n2/index-builds"] = () => json({ id: "i", status: "ready" });
    routes["POST /conversations"] = () => json({ id: "v" });
    // The delete answers late, after the next file is already being sent.
    const server = globalThis.fetch;
    vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
      if (init?.method !== "DELETE") return server(url, init);
      await new Promise<void>((done) => (finishDelete = done));
      rows = rows.filter((c) => !url.endsWith(`/${c.id}`));
      return new Response(null, { status: 204 });
    });
    show(panel({ newChat: { collections: [], selectedId: null, chosen: false, onSelect: () => {} } }), true);
    attach(file("notes.md", 9));
    ask("Why?");
    await screen.findByRole("alert");
    fireEvent.click(screen.getByRole("button", { name: "Remove notes.md" }));
    expect(screen.queryByRole("alert")).toBeNull();
    attach(file("notes.md", 2));
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await new Promise((r) => setTimeout(r, 50));
    expect(made("POST /collections")).toHaveLength(1); // waits for the empty one to go
    finishDelete();
    await waitFor(() => expect(made("POST /conversations/v/messages")).toHaveLength(1));
    expect(rows.map((c) => c.id)).toEqual(["c1", "n2"]);
    expect(JSON.parse(made("POST /collections")[1].init!.body as string)).toEqual({ name: "notes" });
  });
});

describe("limits before upload", () => {
  it("takes 5 MB in the demo and 50 MB otherwise", () => {
    const big = file("big.pdf", 5 * 1024 * 1024 + 1);
    expect(checkFiles([big]).accepted).toHaveLength(1);
    setDemoMode(true);
    expect(checkFiles([big]).problems).toEqual(["big.pdf is larger than 5 MB, the most the demo takes."]);
  });

  it("says where the files go and how much is taken, before one is chosen", () => {
    show(panel(), true);
    expect(note()).toBeTruthy();
    expect(screen.getByText(/up to 5 MB, about 18 pages/)).toBeTruthy();
  });

  it("changes nothing outside the demo", async () => {
    show(panel(), false);
    expect(note()).toBeNull();
    expect(screen.getByText(/up to 50 MB/)).toBeTruthy();
    routes["POST /collections/c1/documents"] = () => json({ documents: [{ status: "created" }, { status: "created" }] });
    attach(file("a.md"), file("b.md"));
    ask("Why?");
    await waitFor(() => expect(names("POST /collections/c1/documents")).toEqual([["a.md", "b.md"]]));
  });
});

describe("the Documents page", () => {
  const upload = async (...files: File[]) => {
    await screen.findByRole("button", { name: "Upload documents" });
    const input = document.querySelector('input[type="file"]')!;
    fireEvent.change(input, { target: { files } });
  };

  it("sends one file at a time and says which failed and which were not sent", async () => {
    routes["POST /collections/c1/documents"] = refuse(429, "daily_limit", LIMIT);
    show(<CollectionsManager selectedId="c1" onSelect={() => {}} />, true);
    await upload(file("a.md"), file("b.md"));
    expect(note()).toBeTruthy();
    expect((await screen.findByRole("alert")).textContent).toBe(`a.md: ${LIMIT} Not uploaded: b.md.`);
    expect(names("POST /collections/c1/documents")).toEqual([["a.md"]]);
  });

  it("shows why a build was refused, with no Retry", async () => {
    routes["GET /collections/c1/index-builds"] = () => json({ items: [{ id: "i", status: "failed" }] });
    routes["GET /index-builds/i"] = () =>
      json({ id: "i", status: "failed", error: LIMIT, error_code: "daily_limit" });
    show(<CollectionsManager selectedId="c1" onSelect={() => {}} />, true);
    expect((await screen.findByRole("alert")).textContent).toBe(LIMIT);
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
  });

  it("shows a refused new collection", async () => {
    routes["POST /collections"] = refuse(429, "daily_limit", LIMIT);
    show(<CollectionsManager selectedId={null} onSelect={() => {}} />, true);
    fireEvent.change(screen.getByRole("textbox", { name: "New collection name" }), { target: { value: "x" } });
    fireEvent.click(screen.getByRole("button", { name: "Create collection" }));
    expect((await screen.findByRole("alert")).textContent).toBe(LIMIT);
  });

  it("is unchanged outside the demo", async () => {
    show(<CollectionsManager selectedId="c1" onSelect={() => {}} />, false);
    await screen.findByRole("button", { name: "Upload documents" });
    expect(note()).toBeNull();
  });
});

describe("Delete my data", () => {
  const sidebar = <AppSidebar selectedId={null} onNavigate={() => {}} onSearch={() => {}} onCollapse={() => {}} />;
  const open = async () => {
    fireEvent.click(await screen.findByRole("button", { name: "Delete my data" }));
    return screen.getByRole("alertdialog");
  };
  const enter = async () => {
    createVisitor();
    window.localStorage.setItem(COLLECTION_KEY, "c1");
    render(
      <QueryClientProvider client={new QueryClient()}>
        <DemoGate>{sidebar}</DemoGate>
      </QueryClientProvider>,
    );
    await open();
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
  };

  it("is not offered outside the demo", () => {
    show(sidebar, false);
    expect(screen.queryByRole("button", { name: "Delete my data" })).toBeNull();
  });

  it("says what happens to the data, and can be cancelled with the keyboard", async () => {
    show(sidebar, true);
    const dialog = await open();
    expect(dialog.textContent).toContain("disappear now and are erased from the server soon after");
    fireEvent.keyDown(dialog, { key: "Escape" });
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(made("DELETE /my-data")).toHaveLength(0);
  });

  it("erases, forgets the visitor and returns to the welcome page", async () => {
    routes["DELETE /my-data"] = () => new Response(null, { status: 204 });
    await enter();
    expect(await screen.findByRole("button", { name: "Try the demo" })).toBeTruthy();
    expect(getVisitor()).toBeNull();
    expect(window.localStorage.getItem(COLLECTION_KEY)).toBe("");
  });

  it("keeps everything and says so when it fails", async () => {
    routes["DELETE /my-data"] = refuse(503, "unavailable", "The server is busy.");
    await enter();
    expect((await screen.findByRole("alert")).textContent).toBe("Could not delete your data: The server is busy.");
    expect(getVisitor()).not.toBeNull();
    expect(window.localStorage.getItem(COLLECTION_KEY)).toBe("c1");
  });
});
