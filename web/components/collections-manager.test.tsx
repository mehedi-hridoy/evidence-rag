// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { CollectionsManager } from "./collections-manager";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const res = (body: unknown, status = 200) =>
  new Response(body === null ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
const notFound = () =>
  res({ error: { code: "not_found", message: "Collection not found", retryable: false } }, 404);

type Call = { method: string; path: string; body?: unknown };

function setup(over: (c: Call) => Response | undefined = () => undefined, selectedId: string | null = null) {
  const calls: Call[] = [];
  let items = [
    { id: "c1", name: "Alpha", created_at: "", document_count: 1, active_build_id: "b1" },
  ];
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    const path = url.replace(/^.*\/api\/v1/, "");
    const call: Call = {
      method: init?.method ?? "GET",
      path,
      body: typeof init?.body === "string" ? JSON.parse(init.body) : undefined,
    };
    calls.push(call);
    const o = over(call);
    if (o) return o;
    if (call.method === "GET" && path.startsWith("/collections?")) return res({ items, next_cursor: null });
    if (call.method === "GET" && path === "/collections/c1/documents")
      return res({ items: [{ id: "d1", filename: "a.md", content_hash: "h", created_at: "", char_count: 3 }] });
    if (call.method === "GET" && path === "/collections/c1/index-builds") return res({ items: [] });
    if (call.method === "PATCH") {
      items = [{ ...items[0], name: (call.body as { name: string }).name }];
      return res({ id: "c1", name: items[0].name, created_at: "" });
    }
    if (call.method === "DELETE") {
      if (path.startsWith("/collections/c1?")) items = [];
      return res(null, 204);
    }
    return res({});
  });
  const onSelect = vi.fn();
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <CollectionsManager selectedId={selectedId} onSelect={onSelect} />
    </QueryClientProvider>,
  );
  return { calls, onSelect };
}

describe("CollectionsManager", () => {
  it("renames inline: PATCH then shows the new name", async () => {
    const { calls } = setup();
    fireEvent.click(await screen.findByLabelText("Rename Alpha"));
    const input = screen.getByLabelText("Collection name");
    fireEvent.change(input, { target: { value: "Beta" } });
    fireEvent.submit(input.closest("form") as HTMLFormElement);
    await screen.findByText("Beta");
    expect(calls.find((c) => c.method === "PATCH")).toMatchObject({
      path: "/collections/c1",
      body: { name: "Beta" },
    });
  });

  it("Escape cancels a rename without a request", async () => {
    const { calls } = setup();
    fireEvent.click(await screen.findByLabelText("Rename Alpha"));
    fireEvent.keyDown(screen.getByLabelText("Collection name"), { key: "Escape" });
    await screen.findByText("Alpha");
    expect(calls.some((c) => c.method === "PATCH")).toBe(false);
  });

  it("delete needs confirmation; cancel sends nothing, confirm deletes and deselects", async () => {
    const { calls, onSelect } = setup(undefined, "c1");
    fireEvent.click(await screen.findByLabelText("Delete Alpha"));
    fireEvent.click(screen.getByText("Cancel"));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);

    fireEvent.click(screen.getByLabelText("Delete Alpha"));
    expect(screen.getByRole("alertdialog")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(onSelect).toHaveBeenCalledWith(null));
    expect(calls.find((c) => c.method === "DELETE")?.path).toBe("/collections/c1?with_contents=true");
    await screen.findByText(/No collections yet/);
  });

  it("deletes a document after confirmation", async () => {
    const { calls } = setup(undefined, "c1");
    fireEvent.click(await screen.findByLabelText("Delete a.md"));
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    await waitFor(() =>
      expect(calls.find((c) => c.method === "DELETE")?.path).toBe("/collections/c1/documents/d1"),
    );
  });

  it("a 404 on delete shows a notice, refreshes and deselects", async () => {
    const { onSelect, calls } = setup(
      (c) => (c.method === "DELETE" ? notFound() : undefined),
      "c1",
    );
    fireEvent.click(await screen.findByLabelText("Delete Alpha"));
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    await screen.findByText(/no longer exists/);
    expect(onSelect).toHaveBeenCalledWith(null);
    expect(screen.queryByRole("alert")).toBeNull();
    expect(calls.filter((c) => c.path.startsWith("/collections?")).length).toBeGreaterThan(1);
  });

  it("says that documents and chats go with the collection", async () => {
    setup();
    fireEvent.click(await screen.findByLabelText("Delete Alpha"));
    expect(screen.getByRole("alertdialog").textContent).toMatch(/documents and all its chats/);
  });

  it("a non-404 delete error (409) is shown as an alert", async () => {
    setup((c) =>
      c.method === "DELETE"
        ? res({ error: { code: "conflict", message: "Collection is not empty", retryable: false } }, 409)
        : undefined,
    );
    fireEvent.click(await screen.findByLabelText("Delete Alpha"));
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/not empty/);
  });

  it("a 404 on rename shows the notice", async () => {
    setup((c) => (c.method === "PATCH" ? notFound() : undefined));
    fireEvent.click(await screen.findByLabelText("Rename Alpha"));
    const input = screen.getByLabelText("Collection name");
    fireEvent.change(input, { target: { value: "Zed" } });
    fireEvent.submit(input.closest("form") as HTMLFormElement);
    await screen.findByText(/no longer exists/);
  });

  it("filters a long document list by name", async () => {
    const docs = Array.from({ length: 159 }, (_, i) => ({
      id: `d${i}`,
      filename: `note-${i}.md`,
      content_hash: "h",
      created_at: "",
      char_count: 1,
    }));
    setup((c) => (c.path === "/collections/c1/documents" ? res({ items: docs }) : undefined), "c1");
    expect((await screen.findByTestId("document-count")).textContent).toBe("159 documents");
    fireEvent.change(screen.getByLabelText("Filter documents"), { target: { value: "NOTE-15" } });
    // note-15 and note-150..158.
    expect(screen.getByTestId("document-count").textContent).toBe("10 of 159 documents");
    expect(screen.queryByText("note-1.md")).toBeNull();
    expect(screen.getByText("note-158.md")).toBeTruthy();
  });
});
