// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ApiMessage } from "./api";
import * as api from "./api";
import { langAttr } from "./lang";
import { useConversation } from "./use-chat";

vi.mock("./api", async () => {
  const actual = await vi.importActual<typeof import("./api")>("./api");
  return {
    ...actual,
    listMessages: vi.fn(),
    sendMessage: vi.fn(),
    createConversation: vi.fn(),
    cancelGeneration: vi.fn(),
    streamGeneration: vi.fn(),
    regenerateMessage: vi.fn(),
  };
});

const m = vi.mocked(api);

const assistant = (status: "streaming" | "completed" | "cancelled", text = ""): ApiMessage => ({
  id: "a1",
  seq: 2,
  role: "assistant",
  content: null,
  created_at: "",
  generation: {
    id: "g1",
    status,
    text,
    finish_reason: null,
    error: null,
    trace_id: null,
    started_at: "",
    finished_at: null,
    citations: [],
  },
});
const user: ApiMessage = { id: "u1", seq: 1, role: "user", content: "q", created_at: "", generation: null };

const wrapper = ({ children }: { children: ReactNode }) => (
  <QueryClientProvider client={new QueryClient()}>{children}</QueryClientProvider>
);

const ev = (event: string, data: object) => ({ id: "1", event, data: JSON.stringify(data), seq: 1 });

beforeEach(() => vi.resetAllMocks());

describe("useConversation", () => {
  it("resumes a streaming generation on load by replaying its events", async () => {
    m.listMessages
      .mockResolvedValueOnce({ items: [user, assistant("streaming")], next_before_seq: null })
      .mockResolvedValue({ items: [user, assistant("completed", "Hello [c1].")], next_before_seq: null });
    m.streamGeneration.mockImplementation(async (_g, onEvent) => {
      onEvent(ev("message.delta", { text: "Hello " }));
      onEvent(ev("message.delta", { text: "[c1]." }));
      onEvent(ev("verification.completed", { sentences: [] }));
    });
    const { result } = renderHook(
      () => useConversation({ collectionId: "c", initialConversationId: "conv" }),
      { wrapper },
    );
    await waitFor(() => expect(result.current.messages[1]?.status).toBe("completed"));
    expect(m.streamGeneration.mock.calls[0][0]).toBe("g1");
    expect(result.current.messages[1].text).toBe("Hello [c1].");
    expect(result.current.busy).toBe(false);
  });

  it("tags streamed Bangla text with lang=bn despite a stale stored language (replay)", async () => {
    const bn = "আমি তোমাকে ভালোবাসি।";
    const stale = assistant("streaming", "old");
    stale.generation!.language = "en";
    m.listMessages
      .mockResolvedValueOnce({ items: [user, stale], next_before_seq: null })
      .mockResolvedValue({ items: [user, assistant("streaming", bn)], next_before_seq: null });
    let seen: string | undefined = "unset";
    const { result } = renderHook(
      () => useConversation({ collectionId: "c", initialConversationId: "conv" }),
      { wrapper },
    );
    m.streamGeneration.mockImplementation(async (_g, onEvent) => {
      onEvent(ev("message.delta", { text: bn }));
      await waitFor(() => expect(result.current.messages[1].text).toBe(bn));
      seen = langAttr(result.current.messages[1]);
      throw new api.ApiError(409, "generation_not_live", "gone", false);
    });
    await waitFor(() => expect(seen).not.toBe("unset"));
    expect(seen).toBe("bn");
  });

  it("tags streamed Bangla text with lang=bn after regenerate despite a stale language", async () => {
    const bn = "আমি তোমাকে ভালোবাসি।";
    const done = assistant("completed", "Hello.");
    done.generation!.language = "en";
    m.listMessages.mockResolvedValue({ items: [user, done], next_before_seq: null });
    m.regenerateMessage.mockResolvedValue({ generation_id: "g2" } as never);
    let seen: string | undefined = "unset";
    m.streamGeneration.mockImplementation(async (_g, onEvent) => {
      onEvent(ev("message.delta", { text: bn }));
      await new Promise((r) => setTimeout(r, 20));
      seen = langAttr(resultRef.current.messages[1]);
    });
    const resultRef = { current: null as unknown as ReturnType<typeof useConversation> };
    const { result } = renderHook(
      () => (resultRef.current = useConversation({ collectionId: "c", initialConversationId: "conv" })),
      { wrapper },
    );
    await waitFor(() => expect(result.current.messages[1]?.status).toBe("completed"));
    await act(async () => {
      await result.current.regenerate("a1");
    });
    await waitFor(() => expect(seen).not.toBe("unset"));
    expect(seen).toBe("bn");
  });

  it("forgets that the old answer was a general one when regenerating", async () => {
    const done = assistant("completed", "Paris.");
    done.generation!.finish_reason = "general";
    m.listMessages.mockResolvedValue({ items: [user, done], next_before_seq: null });
    m.regenerateMessage.mockResolvedValue({ generation_id: "g2" } as never);
    m.streamGeneration.mockImplementation(async (_g, onEvent) => {
      onEvent(ev("retrieval.completed", { chunks: [], general: false }));
      onEvent(ev("message.delta", { text: "It ends in May." }));
      await new Promise(() => {});
    });
    const { result } = renderHook(
      () => useConversation({ collectionId: "c", initialConversationId: "conv" }),
      { wrapper },
    );
    await waitFor(() => expect(result.current.messages[1]?.finishReason).toBe("general"));
    await act(async () => {
      await result.current.regenerate("a1");
    });
    await waitFor(() => expect(result.current.messages[1]?.text).toBe("It ends in May."));
    expect(result.current.messages[1]?.finishReason).toBeNull();
  });

  it("reconciles over REST when the stream answers 409", async () => {
    m.listMessages
      .mockResolvedValueOnce({ items: [user, assistant("streaming")], next_before_seq: null })
      .mockResolvedValue({ items: [user, assistant("completed", "Done.")], next_before_seq: null });
    m.streamGeneration.mockRejectedValue(new api.ApiError(409, "generation_not_live", "gone", false));
    const { result } = renderHook(
      () => useConversation({ collectionId: "c", initialConversationId: "conv" }),
      { wrapper },
    );
    await waitFor(() => expect(result.current.messages[1]?.status).toBe("completed"));
    expect(result.current.messages[1].text).toBe("Done.");
    expect(result.current.error).toBeNull();
  });

  it("stop cancels, then generation.cancelled ends the message with partial text", async () => {
    let emit: (e: ReturnType<typeof ev>) => void = () => {};
    let finish: () => void = () => {};
    m.createConversation.mockResolvedValue({ id: "conv" } as never);
    m.sendMessage.mockResolvedValue({
      user_message: user,
      assistant_message_id: "a1",
      generation_id: "g1",
      events_url: "",
    });
    m.streamGeneration.mockImplementation(
      (_g, onEvent) =>
        new Promise<void>((resolve) => {
          emit = (e) => void onEvent(e);
          finish = resolve;
        }),
    );
    m.cancelGeneration.mockResolvedValue({ generation_id: "g1", status: "streaming" });
    m.listMessages.mockResolvedValue({
      items: [user, assistant("cancelled", "part")],
      next_before_seq: null,
    });

    const { result } = renderHook(() => useConversation({ collectionId: "c", initialConversationId: null }), {
      wrapper,
    });
    await act(async () => {
      expect(await result.current.send("q")).toBe(true);
    });
    await waitFor(() => expect(result.current.busy).toBe(true));
    act(() => emit(ev("message.delta", { text: "part" })));
    await act(async () => {
      await result.current.stop();
    });
    expect(m.cancelGeneration).toHaveBeenCalledWith("g1");
    expect(result.current.stopping).toBe(true);
    act(() => {
      emit(ev("generation.cancelled", { partial_length: 4 }));
      finish();
    });
    await waitFor(() => expect(result.current.stopping).toBe(false));
    await waitFor(() => expect(result.current.messages[1].status).toBe("cancelled"));
    expect(result.current.messages[1].text).toBe("part");
    expect(result.current.busy).toBe(false);
  });

  it("does not send twice while a send is in flight and reuses the idempotency key on retry", async () => {
    m.createConversation.mockResolvedValue({ id: "conv" } as never);
    m.sendMessage.mockRejectedValueOnce(new api.ApiError(0, "network_error", "down", true));
    const { result } = renderHook(() => useConversation({ collectionId: "c", initialConversationId: null }), {
      wrapper,
    });
    await act(async () => {
      expect(await result.current.send("q")).toBe(false);
    });
    m.sendMessage.mockResolvedValue({ user_message: user, assistant_message_id: "a1", generation_id: "g1", events_url: "" });
    m.streamGeneration.mockResolvedValue(undefined);
    m.listMessages.mockResolvedValue({ items: [user, assistant("completed", "x")], next_before_seq: null });
    await act(async () => {
      await result.current.send("q");
    });
    expect(m.sendMessage.mock.calls[0][2]).toBe(m.sendMessage.mock.calls[1][2]);
  });
});

describe("a fresh conversation", () => {
  it("leaves the open chat and starts one on the other collection", async () => {
    m.listMessages.mockResolvedValue({ items: [user, assistant("completed", "Hi.")], next_before_seq: null });
    m.createConversation.mockResolvedValue({ id: "new" } as Awaited<ReturnType<typeof api.createConversation>>);
    m.sendMessage.mockResolvedValue({
      user_message: { ...user, id: "u2" },
      assistant_message_id: "a2",
      generation_id: "g2",
      events_url: "",
    });
    m.streamGeneration.mockResolvedValue();
    const onCreated = vi.fn();
    const { result } = renderHook(
      () => useConversation({ collectionId: "sample", initialConversationId: "old", onCreated }),
      { wrapper },
    );
    await waitFor(() => expect(result.current.messages).toHaveLength(2));
    await act(async () => {
      await result.current.send("q2", "mine", true);
    });
    expect(m.createConversation).toHaveBeenCalledWith("mine");
    expect(m.sendMessage.mock.calls[0][0]).toBe("new");
    expect(onCreated).toHaveBeenCalledWith("new", "mine");
    expect(result.current.messages.map((x) => x.id)).not.toContain("a1");
  });
});
