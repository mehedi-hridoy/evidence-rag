// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import * as api from "./api";
import { useAsk } from "./use-pipeline";

vi.mock("./api", async (load) => ({
  ...(await load<typeof import("./api")>()),
  createConversation: vi.fn(),
  sendMessage: vi.fn(),
  streamGeneration: vi.fn(),
  listGenerations: vi.fn(),
  cancelGeneration: vi.fn(),
}));

const wrapper = ({ children }: { children: React.ReactNode }) => (
  <QueryClientProvider client={new QueryClient()}>{children}</QueryClientProvider>
);
let chats = 0;
beforeEach(() => {
  chats = 0;
  vi.mocked(api.createConversation).mockImplementation(async () => ({ id: `chat${++chats}` }) as api.Conversation);
  vi.mocked(api.sendMessage).mockReset().mockResolvedValue({ generation_id: "g", assistant_message_id: "a" } as api.SentMessage);
  vi.mocked(api.streamGeneration).mockImplementation(async (_, onEvent) => {
    onEvent({ id: "1", seq: 1, event: "message.delta", data: '{"text":"Hi"}' });
    onEvent({ id: "2", seq: 2, event: "verification.completed", data: '{"sentences":[]}' });
  });
  vi.mocked(api.listGenerations).mockResolvedValue([]);
  vi.mocked(api.cancelGeneration).mockReset().mockResolvedValue({ status: "streaming" } as never);
});
afterEach(cleanup);

it("asks follow-ups in the same chat, and another collection in a new one", async () => {
  const { result } = renderHook(() => useAsk(), { wrapper });
  await act(async () => void (await result.current.ask("one", "A")));
  await act(async () => void (await result.current.ask("two", "A")));
  await act(async () => void (await result.current.ask("three", "B")));
  expect(vi.mocked(api.sendMessage).mock.calls.map((c) => [c[0], c[1]])).toEqual([["chat1", "one"], ["chat1", "two"], ["chat2", "three"]]);
  expect(result.current.live?.outcome).toBe("completed");
  expect(result.current.busy).toBe(false);
});

it("starts a new chat when the old one was removed meanwhile", async () => {
  const { result } = renderHook(() => useAsk(), { wrapper });
  await act(async () => void (await result.current.ask("one", "A")));
  vi.mocked(api.sendMessage).mockRejectedValueOnce(new api.ApiError(404, "conversation_not_found", "gone", false));
  await act(async () => void (await result.current.ask("two", "A")));
  expect(vi.mocked(api.sendMessage).mock.lastCall?.slice(0, 2)).toEqual(["chat2", "two"]);
  expect(result.current.error).toBeNull();
});

it("stops an answer that had no id yet when Stop was pressed", async () => {
  let accept: (m: api.SentMessage) => void = () => {};
  vi.mocked(api.sendMessage).mockReturnValueOnce(new Promise((r) => (accept = r)));
  const { result } = renderHook(() => useAsk(), { wrapper });
  let asking: Promise<boolean>;
  await act(async () => void (asking = result.current.ask("one", "A")));
  await act(async () => void (await result.current.stop()));
  expect(api.cancelGeneration).not.toHaveBeenCalled();
  await act(async () => {
    accept({ generation_id: "g", assistant_message_id: "a" } as api.SentMessage);
    await asking;
  });
  expect(api.cancelGeneration).toHaveBeenCalledWith("g");
});

it("keeps the question when it was not accepted", async () => {
  vi.mocked(api.sendMessage).mockRejectedValueOnce(new api.ApiError(503, "busy", "Busy", true));
  const { result } = renderHook(() => useAsk(), { wrapper });
  let ok = true;
  await act(async () => void (ok = await result.current.ask("one", "A")));
  expect([ok, result.current.live, result.current.error]).toEqual([false, null, "Busy"]);
});
