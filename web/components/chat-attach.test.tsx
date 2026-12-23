// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Collection } from "@/lib/api";

const api = vi.hoisted(() => ({
  createCollection: vi.fn(),
  listCollections: vi.fn(),
  uploadDocuments: vi.fn(),
  startIndexBuild: vi.fn(),
  getIndexBuild: vi.fn(),
}));
vi.mock("@/lib/api", async (original) => ({
  ...(await original<typeof import("@/lib/api")>()),
  ...api,
}));
const chat = vi.hoisted(() => ({ send: vi.fn(), error: null as string | null }));
vi.mock("@/lib/use-chat", () => ({
  useConversation: () => ({
    messages: [],
    loading: false,
    busy: false,
    stopping: false,
    error: chat.error,
    errorKind: chat.error ? "send" : null,
    hasOlder: false,
    send: chat.send,
    regenerate: vi.fn(),
    stop: vi.fn(),
    loadOlder: vi.fn(),
  }),
}));

import { ApiError } from "@/lib/api";
import { ChatPanel, type ChatPanelProps } from "./chat-panel";

const handbook: Collection = { id: "c1", name: "Handbook", created_at: "", document_count: 1, active_build_id: "b" };
const onSelect = vi.fn();

beforeEach(() => {
  api.createCollection.mockResolvedValue({ id: "n1" });
  api.listCollections.mockResolvedValue({ items: [] });
  api.uploadDocuments.mockResolvedValue({ documents: [{ status: "created" }] });
  api.startIndexBuild.mockResolvedValue({ id: "b1", status: "ready" });
  chat.send.mockResolvedValue(true);
});
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
  chat.error = null;
});

function setup(over: Partial<ChatPanelProps> = {}) {
  const props: ChatPanelProps = {
    collectionId: "c1",
    conversationId: null,
    indexed: true,
    active: null,
    onCreated: () => {},
    onOpenSource: () => {},
    onReload: () => {},
    newChat: { collections: [handbook], selectedId: "c1", chosen: false, onSelect },
    ...over,
  };
  const client = new QueryClient();
  return render(
    <QueryClientProvider client={client}>
      <ChatPanel {...props} />
    </QueryClientProvider>,
  );
}

const file = (name: string, text = "body") => new File([text], name);
const attach = (...files: File[]) =>
  fireEvent.change(screen.getByTestId("attach-input"), { target: { files } });
const type = (value: string) =>
  fireEvent.change(screen.getByRole("textbox", { name: "Ask a question" }), { target: { value } });
const send = () => fireEvent.click(screen.getByRole("button", { name: "Send" }));
const target = () => screen.getByTestId("attach-target").textContent;
const box = () => screen.getByRole("textbox", { name: "Ask a question" }) as HTMLTextAreaElement;

describe("attaching in a new chat", () => {
  it("shows chips and a new collection as the target, and uploads nothing before Send", () => {
    setup();
    attach(file("ছুটির নীতি.md"), file("b.txt"));
    expect(target()).toBe("Files will go into a new collection, ছুটির নীতি");
    expect(screen.getByRole("button", { name: "Collection: New: ছুটির নীতি" })).toBeTruthy();
    expect(screen.getByText("ছুটির নীতি.md").getAttribute("lang")).toBe("bn");
    fireEvent.click(screen.getByRole("button", { name: "Remove b.txt" }));
    expect(screen.queryByText("b.txt")).toBeNull();
    expect(api.createCollection).not.toHaveBeenCalled();
    expect(api.uploadDocuments).not.toHaveBeenCalled();
  });

  it("can be pointed at an existing collection, and keeps an earlier choice", async () => {
    setup();
    attach(file("a.md"));
    fireEvent.click(screen.getByRole("button", { name: "Collection: New: a" }));
    fireEvent.click(screen.getByRole("button", { name: "Handbook" }));
    expect(target()).toBe("Files will be added to Handbook");
    type("q?");
    send();
    await waitFor(() => expect(chat.send).toHaveBeenCalledWith("q?", "c1"));
    expect(api.createCollection).not.toHaveBeenCalled();
    cleanup();

    setup({ newChat: { collections: [handbook], selectedId: "c1", chosen: true, onSelect } });
    attach(file("a.md"));
    expect(target()).toBe("Files will be added to Handbook");
  });

  it("creates, uploads, indexes, then asks in the new collection", async () => {
    setup();
    attach(file("a.md"));
    type("What is leave?");
    send();
    await waitFor(() => expect(chat.send).toHaveBeenCalledWith("What is leave?", "n1"));
    expect(api.createCollection).toHaveBeenCalledWith("a");
    await waitFor(() => expect(screen.queryByText("a.md")).toBeNull());
    expect(box().value).toBe("");
  });

  it("keeps the question and files after a failure; Retry repeats only what failed", async () => {
    api.startIndexBuild.mockRejectedValueOnce(new ApiError(500, "internal_error", "Build broke", true));
    setup();
    attach(file("a.md"));
    type("q?");
    send();
    expect((await screen.findByRole("alert")).textContent).toContain("Build broke");
    expect(box().value).toBe("q?");
    expect(screen.getByText("a.md")).toBeTruthy();
    expect(chat.send).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(chat.send).toHaveBeenCalledTimes(1));
    expect(api.createCollection).toHaveBeenCalledTimes(1);
    expect(api.uploadDocuments).toHaveBeenCalledTimes(1);
  });

  it("indexes files sent without a question, then focuses the composer and asks nothing", async () => {
    api.uploadDocuments.mockResolvedValue({ documents: [{ status: "duplicate" }] });
    setup({ indexed: false, newChat: { collections: [], selectedId: null, chosen: false, onSelect } });
    expect(box().disabled).toBe(true);
    attach(file("a.md"));
    send();
    await waitFor(() => expect(onSelect).toHaveBeenCalledWith("n1"));
    expect(chat.send).not.toHaveBeenCalled();
    expect(screen.queryByRole("list", { name: "Attached files" })).toBeNull();
    expect(screen.getByTestId("attach-problems").textContent).toBe("a.md was already in this collection.");
  });

  it("shows each step and can be stopped before asking", async () => {
    let finish = () => {};
    api.uploadDocuments.mockImplementation(
      () => new Promise((r) => (finish = () => r({ documents: [{ status: "created" }] }))),
    );
    setup();
    attach(file("a.md"));
    type("q?");
    send();
    expect((await screen.findByTestId("attach-status")).textContent).toBe("Uploading the files...");
    expect(box().readOnly).toBe(true);
    expect((screen.getByRole("button", { name: "Remove a.md" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
    await act(async () => finish());
    expect(screen.queryByTestId("attach-status")).toBeNull();
    expect(api.startIndexBuild).not.toHaveBeenCalled();
    expect(chat.send).not.toHaveBeenCalled();
    expect(box().value).toBe("q?");
  });
});

describe("attaching in an existing chat", () => {
  const existing = { conversationId: "x", newChat: undefined, collectionName: "Handbook" };

  it("names the chat's collection and adds to it", async () => {
    setup(existing);
    attach(file("a.md"));
    expect(target()).toBe("Files will be added to Handbook");
    type("q?");
    send();
    await waitFor(() => expect(chat.send).toHaveBeenCalledWith("q?", "c1"));
    expect(api.createCollection).not.toHaveBeenCalled();
    expect(api.uploadDocuments).toHaveBeenCalledWith("c1", expect.any(Array));
  });

  it("takes dropped and pasted files and says why one is refused", () => {
    const { container } = setup(existing);
    const section = container.querySelector("section")!;
    const dataTransfer = { types: ["Files"], files: [file("d.md")] };
    fireEvent.dragOver(section, { dataTransfer });
    expect(screen.getByText("Drop files to attach")).toBeTruthy();
    fireEvent.drop(section, { dataTransfer });
    expect(screen.queryByText("Drop files to attach")).toBeNull();
    fireEvent.paste(window, { clipboardData: { files: [file("p.txt")], getData: () => "" } });
    fireEvent.paste(window, { clipboardData: { files: [file("shot.png")], getData: () => "" } });
    expect(screen.getByText("d.md")).toBeTruthy();
    expect(screen.getByText("p.txt")).toBeTruthy();
    expect(screen.getByTestId("attach-problems").textContent).toContain("shot.png: only .md");
    // Text copied together with its picture stays a text paste.
    const handled = !fireEvent.paste(window, {
      clipboardData: { files: [file("image.png")], getData: () => "copied words" },
    });
    expect(handled).toBe(false);
  });
});
