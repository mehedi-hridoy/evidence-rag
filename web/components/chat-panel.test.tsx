// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render as rtlRender, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ChatMessage } from "@/lib/chat-model";

const chat = vi.hoisted(() => ({ messages: [] as ChatMessage[], send: vi.fn(async () => true) }));
vi.mock("@/lib/use-chat", () => ({
  useConversation: () => ({
    messages: chat.messages,
    loading: false,
    busy: false,
    stopping: false,
    error: null,
    errorKind: null,
    hasOlder: false,
    send: chat.send,
    regenerate: vi.fn(),
    stop: vi.fn(),
    loadOlder: vi.fn(),
  }),
}));

import { ChatPanel } from "./chat-panel";

afterEach(() => {
  cleanup();
  chat.messages = [];
  vi.useRealTimers();
});

const client = new QueryClient();
const render = (ui: React.ReactElement) =>
  rtlRender(ui, {
    wrapper: ({ children }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>,
  });

const answer = (text: string, extra: Partial<ChatMessage> = {}): ChatMessage => ({
  id: "a",
  seq: 2,
  role: "assistant",
  text,
  status: "streaming",
  generationId: "g",
  sources: {},
  error: null,
  finishReason: null,
  traceId: null,
  unsupported: [],
  ...extra,
});

const panel = () => (
  <ChatPanel
    collectionId="c"
    conversationId="x"
    indexed
    active={null}
    onCreated={() => {}}
    onOpenSource={() => {}}
    onReload={() => {}}
  />
);

/** jsdom has no layout: give the thread a 1000px content in a 400px window. */
function fakeLayout(el: HTMLElement) {
  Object.defineProperty(el, "scrollHeight", { configurable: true, value: 1000 });
  Object.defineProperty(el, "clientHeight", { configurable: true, value: 400 });
}

describe("ChatPanel", () => {
  it("greets on an empty chat", () => {
    render(panel());
    expect(screen.getByRole("heading", { name: "What would you like to know?" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "What it cannot do" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Summarise this document" }));
    expect(chat.send).toHaveBeenCalledWith("Summarise this document");
  });

  it("asks for a document first when there is none", () => {
    render(<ChatPanel {...panel().props} indexed={false} />);
    expect(screen.getByLabelText("Add a document")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Summarise this document" })).toBeNull();
  });

  it("follows the answer only while the reader is at the bottom", () => {
    chat.messages = [answer("one")];
    const view = render(panel());
    const el = screen.getByTestId("thread-scroll");
    fakeLayout(el);

    el.scrollTop = 100; // the reader scrolled up
    fireEvent.scroll(el);
    chat.messages = [answer("one two")];
    view.rerender(panel());
    expect(el.scrollTop).toBe(100);

    fireEvent.click(screen.getByRole("button", { name: "Jump to latest" }));
    expect(el.scrollTop).toBe(1000);
    expect(screen.queryByRole("button", { name: "Jump to latest" })).toBeNull();

    el.scrollTop = 560; // 1000 - 560 - 400 = 40px from the end: still "at the bottom"
    fireEvent.scroll(el);
    chat.messages = [answer("one two three")];
    view.rerender(panel());
    expect(el.scrollTop).toBe(1000);
  });

  it("shows that it is searching, counts, and then says how many passages it reads", () => {
    vi.useFakeTimers();
    chat.messages = [answer("")];
    const view = render(panel());
    expect(screen.getByRole("status").textContent).toBe("Searching your documents...");
    act(() => void vi.advanceTimersByTime(4_000));
    expect(screen.queryByTestId("elapsed")).toBeNull();
    act(() => void vi.advanceTimersByTime(16_000));
    expect(screen.getByTestId("elapsed").textContent).toBe("20s");
    expect(screen.getByText(/can take a minute or more/)).toBeTruthy();

    const source = { marker: "c1", chunk_id: null, document_id: null, filename: null, start_char: null, end_char: null };
    chat.messages = [answer("", { sources: { c1: source } })];
    view.rerender(panel());
    expect(screen.getByRole("status").textContent).toContain("Reading 1 passage...");
    expect(screen.getByTestId("elapsed").getAttribute("aria-hidden")).toBe("true");
  });
});
