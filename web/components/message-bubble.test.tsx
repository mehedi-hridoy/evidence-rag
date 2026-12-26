// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ChatMessage, Source } from "@/lib/chat-model";

const rendered: string[] = [];
vi.mock("react-markdown", () => ({
  default: ({ children }: { children: string }) => {
    rendered.push(children);
    return <div>{children}</div>;
  },
}));
vi.mock("@/lib/workbench-api", () => ({ getTrace: vi.fn() }));
vi.mock("@/lib/api", () => ({
  listGenerations: vi.fn(async () => []),
  getPassage: vi.fn(async () => ({
    document_id: "d1",
    filename: "guide.md",
    start: 10,
    end: 20,
    text: "cited span",
    before: "before ctx ",
    after: " after ctx",
  })),
}));

import { Thread } from "./message-bubble";
import { getTrace } from "@/lib/workbench-api";
import { SourcePane } from "./source-pane";

afterEach(() => {
  cleanup();
  rendered.length = 0;
});

const msg = (id: string, seq: number, text: string, extra: Partial<ChatMessage> = {}): ChatMessage => ({
  id,
  seq,
  role: "assistant",
  text,
  status: "completed",
  generationId: `g${id}`,
  sources: {},
  error: null,
  finishReason: "stop",
  traceId: null,
  unsupported: [],
  ...extra,
});

describe("Thread memoization", () => {
  it("does not re-render finished messages when the streaming one gets a delta", () => {
    const done = msg("a", 1, "finished answer");
    const noop = vi.fn();
    const live = (t: string) => msg("b", 2, t, { status: "streaming" });
    const { rerender } = render(<Thread messages={[done, live("he")]} active={null} onOpenSource={noop} />);
    expect(rendered.filter((t) => t === "finished answer")).toHaveLength(1);
    rerender(<Thread messages={[done, live("hello")]} active={null} onOpenSource={noop} />);
    rerender(<Thread messages={[done, live("hello wor")]} active={null} onOpenSource={noop} />);
    expect(rendered.filter((t) => t === "finished answer")).toHaveLength(1);
    expect(rendered).toContain("hello wor");
  });
});

describe("message states", () => {
  it("styles the abstain answer distinctly", () => {
    render(
      <Thread
        messages={[msg("a", 1, "I could not find this in your documents.", { finishReason: "no_context" })]}
        active={null}
        onOpenSource={vi.fn()}
      />,
    );
    expect(screen.getByText("Not found in your documents")).toBeTruthy();
  });
  it("marks unsupported sentences and links the trace", () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <Thread
        messages={[msg("a", 1, "Good. Bad claim.", { unsupported: [{ start: 6, end: 16, verdict: "misattributed" }], traceId: "t9" })]}
        active={null}
        onOpenSource={vi.fn()}
      />
      </QueryClientProvider>,
    );
    expect(screen.getByTestId("unsupported").textContent).toContain("Bad claim.");
    const flagged = screen.getByTestId("flagged");
    expect(flagged.getAttribute("title")).toBe("misattributed");
    expect(flagged.className).toContain("underline");
    expect(screen.getByRole("link", { name: "Trace" }).getAttribute("href")).toBe("/workbench/traces/t9");
  });
  it("shows no regenerate button", () => {
    render(<Thread messages={[msg("a", 1, "x")]} active={null} onOpenSource={vi.fn()} />);
    expect(screen.queryByRole("button", { name: /regenerate/i })).toBeNull();
  });
});

describe("SourcePane", () => {
  it("shows filename, heading path and the highlighted span between context", async () => {
    const source: Source = {
      marker: "c1",
      chunk_id: "k",
      document_id: "d1",
      filename: "guide.md",
      start_char: 10,
      end_char: 20,
      heading_path: ["Intro", "Setup"],
    };
    render(
      <QueryClientProvider client={new QueryClient()}>
        <SourcePane source={source} onClose={vi.fn()} />
      </QueryClientProvider>,
    );
    expect(screen.getByText(/guide\.md/)).toBeTruthy();
    expect(screen.getByText("Intro > Setup")).toBeTruthy();
    const mark = await waitFor(() => screen.getByText("cited span"));
    expect(mark.tagName).toBe("MARK");
    const passage = screen.getByTestId("cited-passage");
    expect(passage.textContent).toBe("cited span");
    expect(passage.previousSibling?.textContent).toBe("before ctx ");
    expect(passage.nextSibling?.textContent).toBe(" after ctx");
    fireEvent.click(screen.getByLabelText("Close source"));
  });

  it("closes on Escape", () => {
    const onClose = vi.fn();
    const source: Source = { marker: "c1", chunk_id: null, document_id: null, filename: "f.md", start_char: null, end_char: null };
    render(
      <QueryClientProvider client={new QueryClient()}>
        <SourcePane source={source} onClose={onClose} />
      </QueryClientProvider>,
    );
    fireEvent.keyDown(window, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});

describe("Regenerate button", () => {
  const user: ChatMessage = { ...msg("u", 1, "q?"), role: "user", generationId: null };

  it("shows only on the last assistant message and calls back with its id", () => {
    const onRegenerate = vi.fn();
    render(
      <Thread
        messages={[user, msg("a1", 2, "first"), { ...user, id: "u2", seq: 3 }, msg("a2", 4, "second")]}
        active={null}
        onOpenSource={vi.fn()}
        onRegenerate={onRegenerate}
      />,
    );
    const buttons = screen.getAllByRole("button", { name: /regenerate/i });
    expect(buttons).toHaveLength(1);
    fireEvent.click(buttons[0]);
    expect(onRegenerate).toHaveBeenCalledWith("a2");
  });

  it("is disabled while a generation is streaming", () => {
    render(
      <Thread
        messages={[user, msg("a", 2, "done")]}
        active={null}
        onOpenSource={vi.fn()}
        onRegenerate={vi.fn()}
        regenerateDisabled
      />,
    );
    expect((screen.getByRole("button", { name: /regenerate/i }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("is hidden while the message itself streams and shows N / N navigation", () => {
    const { rerender } = render(
      <Thread
        messages={[user, msg("a", 2, "", { status: "streaming" })]}
        active={null}
        onOpenSource={vi.fn()}
        onRegenerate={vi.fn()}
      />,
    );
    expect(screen.queryByRole("button", { name: /regenerate/i })).toBeNull();
    rerender(
      <Thread
        messages={[user, msg("a", 2, "new", { generationCount: 2 })]}
        active={null}
        onOpenSource={vi.fn()}
        onRegenerate={vi.fn()}
      />,
    );
    expect(screen.getByTestId("generation-nav").textContent).toContain("2 / 2");
    expect((screen.getByRole("button", { name: "Next answer" }) as HTMLButtonElement).disabled).toBe(true);
  });
});

describe("lang attribute", () => {
  it("tags a Bangla message and leaves English untagged", () => {
    render(
      <Thread
        messages={[msg("b1", 2, "আমি তোমাকে ভালোবাসি।"), msg("e1", 3, "plain english")]}
        active={null}
        onOpenSource={() => {}}
      />,
    );
    const [bn, en] = screen.getAllByTestId("message-assistant");
    expect(bn.getAttribute("lang")).toBe("bn");
    expect(en.hasAttribute("lang")).toBe(false);
  });

  it("prefers the server language over client detection", () => {
    // Server says bn for text the client heuristic would not tag; and "en" wins over Bangla-looking text.
    render(
      <Thread
        messages={[
          { ...msg("s1", 2, "plain english"), language: "bn" },
          { ...msg("s2", 3, "আমি তোমাকে ভালোবাসি।"), language: "en" },
        ]}
        active={null}
        onOpenSource={() => {}}
      />,
    );
    const [a, b] = screen.getAllByTestId("message-assistant");
    expect(a.getAttribute("lang")).toBe("bn");
    expect(b.hasAttribute("lang")).toBe(false);
  });
});

describe("copy button", () => {
  it("copies the shown answer and says so", async () => {
    const writeText = vi.fn(async () => {});
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
    render(<Thread messages={[msg("a", 1, "the answer [c1]")]} active={null} onOpenSource={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Copy" }));
    expect(writeText).toHaveBeenCalledWith("the answer [c1]");
    expect(await screen.findByRole("button", { name: "Copied" })).toBeTruthy();
  });
});

describe("small talk answer (ADR-0050)", () => {
  it("is a plain answer: no warning, no Not found label, no Regenerate", () => {
    const reply = msg("s", 2, "Hello! I answer questions from your documents.", {
      finishReason: "small_talk",
      traceId: "t1",
    });
    render(<Thread messages={[reply]} active={null} onOpenSource={vi.fn()} onRegenerate={vi.fn()} />);
    expect(screen.queryByRole("button", { name: "Regenerate" })).toBeNull();
    expect(screen.queryByTestId("unsupported")).toBeNull();
    expect(screen.queryByText("Not found in your documents")).toBeNull();
    expect(screen.getByRole("button", { name: "Copy" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Trace" })).toBeTruthy();
  });
});

describe("when nothing was found", () => {
  const none = msg("a", 1, "I could not find this in your documents.", { traceId: "t1" });
  const show = (m: ChatMessage, onAsk = vi.fn(), onOpen = vi.fn()) => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <Thread messages={[m]} active={null} onOpenSource={onOpen} onAsk={onAsk} />
      </QueryClientProvider>,
    );
    return { onAsk, onOpen };
  };
  it("offers a summary and the closest passages, which open in the source pane", async () => {
    vi.mocked(getTrace).mockResolvedValue({
      query: "q", rewritten_query: null, build_id: "b", stages: { vector: { ms: 1, hits: [{ chunk: "k1", rank: 1, score: 0.8 }] } },
      chunks: { k1: { document_id: "d1", filename: "lease.pdf", heading_path: ["Page 4"], start: 5, end: 50, token_count: 9, preview: "Rent is due" } },
    } as never);
    const { onAsk, onOpen } = show(none);
    fireEvent.click(screen.getByRole("button", { name: "Summarise the document" }));
    expect(onAsk).toHaveBeenCalledWith("Summarise this document");
    fireEvent.click(screen.getByRole("button", { name: "Show the closest passages" }));
    fireEvent.click(await screen.findByRole("button", { name: /lease.pdf, Page 4/ }));
    expect(onOpen.mock.lastCall?.[1]).toMatchObject({ document_id: "d1", start_char: 5, end_char: 50 });
  });
  it("says when an answer did not come from the documents", () => {
    show(msg("a", 1, "Paris.", { finishReason: "general" }));
    expect(screen.getByText(/not from your documents/)).toBeTruthy();
    cleanup();
    show(msg("a", 1, "Par", { finishReason: "general", status: "cancelled" }));
    expect(screen.getByText(/not from your documents/)).toBeTruthy();
    expect(screen.queryByText("Not found in your documents")).toBeNull();
  });
  it("says when an overview did not read every page", () => {
    show(msg("a", 1, "It is a lease.", { finishReason: "overview_partial" }));
    expect(screen.getByText(/not every page/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Summarise the document" })).toBeNull();
  });
});
