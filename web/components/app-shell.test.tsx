// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SIDEBAR_KEY } from "@/lib/use-stored";

vi.mock("@/lib/api", () => ({
  listConversations: vi.fn(async () => ({
    items: [
      { id: "a", title: "Leave policy", last_activity_at: new Date().toISOString() },
      { id: "b", title: null, last_activity_at: "2020-01-01T00:00:00Z" },
    ],
    next_cursor: null,
  })),
}));

import { AppShell } from "./app-shell";

beforeEach(() => window.localStorage.clear());
afterEach(cleanup);

const tree = () => (
  <QueryClientProvider client={new QueryClient()}>
    <AppShell title="Handbook" selectedId="a">
      <p>content</p>
    </AppShell>
  </QueryClientProvider>
);
const sidebar = () => document.getElementById("app-sidebar") as HTMLElement;

describe("AppShell", () => {
  it("groups chats by date and marks the open one", async () => {
    render(tree());
    const current = await screen.findByRole("link", { name: "Leave policy" });
    expect(current.getAttribute("aria-current")).toBe("page");
    expect(current.getAttribute("href")).toBe("/chat/a");
    expect(screen.getByRole("heading", { name: "Today" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Older" })).toBeTruthy();
    expect(screen.getAllByRole("link", { name: "New chat" })).toHaveLength(2); // and the action
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Handbook");
  });

  it("remembers that the sidebar was collapsed", () => {
    const first = render(tree());
    fireEvent.click(screen.getByRole("button", { name: "Close sidebar" }));
    expect(sidebar().dataset.collapsed).toBe("true");
    expect(window.localStorage.getItem(SIDEBAR_KEY)).toBe("1");
    first.unmount();
    render(tree());
    expect(sidebar().dataset.collapsed).toBe("true");
    fireEvent.click(screen.getByRole("button", { name: "Show sidebar" }));
    expect(sidebar().dataset.collapsed).toBe("false");
  });

  it("opens the phone drawer and closes it with Escape, the backdrop or a selection", async () => {
    render(tree());
    const open = () => fireEvent.click(screen.getByRole("button", { name: "Open sidebar" }));

    open();
    expect(sidebar().dataset.open).toBe("true");
    expect(document.activeElement).toBe(sidebar());
    fireEvent.keyDown(window, { key: "Escape" });
    expect(sidebar().dataset.open).toBe("false");

    open();
    fireEvent.click(screen.getByTestId("drawer-backdrop"));
    expect(sidebar().dataset.open).toBe("false");

    open();
    fireEvent.click(await screen.findByRole("link", { name: "Leave policy" }));
    expect(sidebar().dataset.open).toBe("false");
    // Closing the drawer is not collapsing the desktop sidebar.
    expect(sidebar().dataset.collapsed).toBe("false");
  });
});
