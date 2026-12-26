// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import { useEffect } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

const nav = vi.hoisted(() => ({ pathname: "/chat/new", search: "collection=c1" }));
const probe = vi.hoisted(() => ({ mounts: 0, props: [] as Array<Record<string, unknown>> }));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  usePathname: () => nav.pathname,
  useSearchParams: () => new URLSearchParams(nav.search),
}));
vi.mock("@/lib/api", () => ({
  getConversation: vi.fn(() => new Promise(() => {})),
  listCollections: vi.fn(async () => ({
    items: [{ id: "c1", name: "C", created_at: "", document_count: 1, active_build_id: "b", test_data: false }],
    next_cursor: null,
  })),
}));
vi.mock("@/components/app-shell", () => ({
  AppShell: ({ children }: { children: React.ReactNode }) => children,
}));
vi.mock("@/components/chat-panel", () => ({
  ChatPanel: (p: { onCreated: (id: string) => void; onReload: () => void } & Record<string, unknown>) => {
    probe.props.push(p);
    useEffect(() => {
      probe.mounts++;
    }, []);
    return (
      <>
        <button onClick={() => p.onCreated("conv-9")}>create</button>
        <button onClick={() => p.onCreated("conv-10")}>create another</button>
        <button onClick={() => p.onReload()}>reload</button>
      </>
    );
  },
}));

import { getConversation } from "@/lib/api";
import { ChatRoute } from "./chat-route";

afterEach(() => {
  cleanup();
  probe.mounts = 0;
  probe.props.length = 0;
  nav.pathname = "/chat/new";
  nav.search = "collection=c1";
});

describe("ChatRoute", () => {
  it("a chat that is gone or another person's offers a new chat, not Retry", async () => {
    nav.pathname = "/chat/conv-1";
    nav.search = "";
    vi.mocked(getConversation).mockRejectedValueOnce(
      Object.assign(new Error("Conversation conv-1 not found"), { status: 404 }),
    );
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ChatRoute />
      </QueryClientProvider>,
    );
    expect((await screen.findByRole("alert")).textContent).toContain("This chat is not here");
    expect(screen.getByRole("link", { name: "New chat" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
  });

  it("keeps the thread mounted when a chat made here starts another one", async () => {
    const qc = new QueryClient();
    const tree = () => (
      <QueryClientProvider client={qc}>
        <ChatRoute />
      </QueryClientProvider>
    );
    const { rerender } = render(tree());
    await act(async () => {});
    const go = async (button: string, pathname: string) => {
      // The page renders once with the new chat and the old address, then the address follows.
      await act(async () => {
        screen.getByText(button).click();
      });
      nav.pathname = pathname;
      nav.search = "";
      rerender(tree());
      await act(async () => {});
    };
    await go("create", "/chat/conv-9");
    await go("create another", "/chat/conv-10");
    expect(probe.mounts).toBe(1);
  });

  it("keeps the thread mounted when the URL changes after the first send creates a chat", async () => {
    const qc = new QueryClient();
    const tree = () => (
      <QueryClientProvider client={qc}>
        <ChatRoute />
      </QueryClientProvider>
    );
    const { rerender } = render(tree());
    await act(async () => {});
    expect(probe.mounts).toBe(1);

    await act(async () => {
      screen.getByText("create").click();
    });
    // What Next does after history.replaceState: the pathname follows, the query is gone.
    nav.pathname = "/chat/conv-9";
    nav.search = "";
    rerender(tree());
    await act(async () => {});

    expect(probe.mounts).toBe(1);
    const last = probe.props.at(-1)!;
    expect(last.collectionId).toBe("c1");
    expect(last.conversationId).toBeNull(); // unchanged mid-stream: no restart of the load effect

    // Retry/reload must target the created conversation, not start a duplicate.
    await act(async () => {
      screen.getByText("reload").click();
    });
    expect(probe.mounts).toBe(2);
    expect(probe.props.at(-1)!.conversationId).toBe("conv-9");
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("ignores a linked collection that no longer exists", async () => {
    nav.search = "collection=gone";
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ChatRoute />
      </QueryClientProvider>,
    );
    const last = () => probe.props.at(-1)! as { collectionId: string; newChat: { chosen: boolean } };
    await waitFor(() => expect(last().collectionId).toBe("c1"));
    expect(last().newChat.chosen).toBe(false);
  });

  it("New chat after a created conversation mounts an empty thread", async () => {
    nav.search = "";
    const qc = new QueryClient();
    const tree = () => (
      <QueryClientProvider client={qc}>
        <ChatRoute />
      </QueryClientProvider>
    );
    const { rerender } = render(tree());
    await act(async () => {});
    await act(async () => {
      screen.getByText("create").click();
    });
    nav.pathname = "/chat/conv-9";
    rerender(tree());
    await act(async () => {});
    expect(probe.mounts).toBe(1);

    nav.pathname = "/chat/new"; // the New chat link
    rerender(tree());
    await act(async () => {});
    expect(probe.mounts).toBe(2);
    expect(probe.props.at(-1)!.conversationId).toBeNull();
  });
});
