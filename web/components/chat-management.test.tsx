// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, deleteConversation, renameConversation, searchConversations } from "@/lib/api";
import { SIDEBAR_KEY } from "@/lib/use-stored";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("@/lib/api", async (original) => {
  const chat = (id: string, title: string) => ({
    id,
    title,
    last_activity_at: new Date().toISOString(),
  });
  return {
    ...(await original<typeof import("@/lib/api")>()),
    listConversations: vi.fn(async () => ({
      items: [chat("a", "Leave policy"), chat("b", "Rivers")],
      next_cursor: null,
    })),
    searchConversations: vi.fn(async (q: string) => ({
      items: q === "zzz" ? [] : [chat("a", "Leave policy"), chat("b", "Rivers")],
      next_cursor: null,
    })),
    renameConversation: vi.fn(async () => ({})),
    deleteConversation: vi.fn(async () => undefined),
  };
});

import { AppShell } from "./app-shell";

beforeEach(() => {
  window.localStorage.clear();
  vi.clearAllMocks();
});
afterEach(cleanup);

const show = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <AppShell selectedId="a">
        <p>content</p>
      </AppShell>
    </QueryClientProvider>,
  );
const sidebar = () => document.getElementById("app-sidebar") as HTMLElement;

async function openMenu(title: string) {
  const link = await screen.findByRole("link", { name: title });
  const button = within(link.closest("li")!).getByRole("button", { name: "Chat options" });
  fireEvent.click(button);
  return button;
}
const choose = (name: string) => fireEvent.click(screen.getByRole("menuitem", { name }));

describe("chat menu", () => {
  it("works by keyboard and gives the focus back", async () => {
    show();
    const button = await openMenu("Rivers");
    const [rename, remove] = screen.getAllByRole("menuitem");
    expect(document.activeElement).toBe(rename);
    fireEvent.keyDown(rename, { key: "ArrowDown" });
    expect(document.activeElement).toBe(remove);
    fireEvent.keyDown(remove, { key: "ArrowDown" });
    expect(document.activeElement).toBe(rename);
    fireEvent.keyDown(rename, { key: "Escape" });
    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(button);
    fireEvent.click(button);
    fireEvent.pointerDown(document.body);
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("renames in the row: Enter and blur save, Escape and blank cancel", async () => {
    show();
    const edit = async () => {
      await openMenu("Rivers");
      choose("Rename");
      return screen.getByRole("textbox", { name: "Chat title" });
    };
    let field = await edit();
    fireEvent.change(field, { target: { value: "  নদী  " } });
    fireEvent.keyDown(field, { key: "Enter" });
    await waitFor(() => expect(renameConversation).toHaveBeenCalledWith("b", "নদী"));
    expect(renameConversation).toHaveBeenCalledTimes(1);

    field = await edit();
    fireEvent.change(field, { target: { value: "Other" } });
    fireEvent.keyDown(field, { key: "Escape" });
    field = await edit();
    fireEvent.change(field, { target: { value: "   " } });
    fireEvent.blur(field);
    expect(renameConversation).toHaveBeenCalledTimes(1);

    field = await edit();
    fireEvent.change(field, { target: { value: "Blurred" } });
    fireEvent.blur(field);
    await waitFor(() => expect(renameConversation).toHaveBeenCalledWith("b", "Blurred"));
  });

  it("asks before deleting, without claiming the data is erased", async () => {
    show();
    await openMenu("Rivers");
    choose("Delete");
    const dialog = screen.getByRole("alertdialog");
    expect(dialog.textContent).toContain(
      '"Rivers" will be removed from your chats. You cannot undo this.',
    );
    expect(dialog.textContent).not.toMatch(/erase|permanent/i);
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(deleteConversation).not.toHaveBeenCalled();

    await openMenu("Rivers");
    choose("Delete");
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(deleteConversation).toHaveBeenCalledWith("b");
    expect(push).not.toHaveBeenCalled();
  });

  it("goes to a new chat after deleting the open one, also when it was already gone", async () => {
    vi.mocked(deleteConversation).mockRejectedValueOnce(
      new ApiError(404, "conversation_not_found", "gone", false),
    );
    show();
    await openMenu("Leave policy");
    choose("Delete");
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/chat/new"));
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("announces a failed delete and stays open", async () => {
    vi.mocked(deleteConversation).mockRejectedValueOnce(new Error("boom"));
    show();
    await openMenu("Rivers");
    choose("Delete");
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Delete" }));
    expect((await screen.findByRole("alert")).textContent).toBe("Could not delete: boom");
    expect(screen.getByRole("alertdialog")).toBeTruthy();
  });

  it("keeps the phone drawer open when Escape closes a dialog", async () => {
    show();
    fireEvent.click(screen.getByRole("button", { name: "Open sidebar" }));
    await openMenu("Rivers");
    fireEvent.keyDown(screen.getByRole("menuitem", { name: "Rename" }), { key: "Escape" });
    await openMenu("Rivers");
    choose("Delete");
    fireEvent.keyDown(screen.getByRole("button", { name: "Cancel" }), { key: "Escape" });
    expect(screen.queryByRole("alertdialog")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Search chats" }));
    fireEvent.keyDown(screen.getByRole("combobox"), { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(sidebar().dataset.open).toBe("true");
  });
});

describe("search chats", () => {
  it("opens with Ctrl+K while the sidebar is collapsed, debounces, and Enter opens a result", async () => {
    window.localStorage.setItem(SIDEBAR_KEY, "1");
    show();
    expect(fireEvent.keyDown(window, { key: "k", ctrlKey: true })).toBe(false); // default prevented
    const input = screen.getByRole("combobox", { name: "Search chats" });
    expect(sidebar().contains(input)).toBe(false);
    expect(screen.getByText("Type to search your chats.")).toBeTruthy();
    fireEvent.change(input, { target: { value: "r" } });
    fireEvent.change(input, { target: { value: "ri" } });
    expect(searchConversations).not.toHaveBeenCalled();
    await screen.findByRole("option", { name: "Rivers" });
    expect(vi.mocked(searchConversations).mock.calls).toEqual([["ri", null]]);

    fireEvent.keyDown(input, { key: "ArrowDown" });
    expect(screen.getByRole("option", { name: "Rivers" }).getAttribute("aria-selected")).toBe("true");
    fireEvent.keyDown(input, { key: "Enter" });
    expect(push).toHaveBeenCalledWith("/chat/b");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("ignores Enter until the results are for the current text", async () => {
    show();
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    const input = screen.getByRole("combobox");
    fireEvent.change(input, { target: { value: "foo" } });
    await screen.findByRole("option", { name: "Rivers" });
    fireEvent.change(input, { target: { value: "bar" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(push).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog")).toBeTruthy();
    await waitFor(() => expect(searchConversations).toHaveBeenCalledWith("bar", null));
    await screen.findByRole("option", { name: "Rivers" });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(push).toHaveBeenCalledWith("/chat/a");
  });

  it("gives the focus back to what opened it", async () => {
    show();
    const button = screen.getByRole("button", { name: "Search chats" });
    button.focus();
    fireEvent.click(button);
    expect(document.activeElement).toBe(screen.getByRole("combobox"));
    fireEvent.keyDown(screen.getByRole("combobox"), { key: "Escape" });
    await waitFor(() => expect(document.activeElement).toBe(button));
  });

  it("does not open over the delete confirmation", async () => {
    show();
    await openMenu("Rivers");
    choose("Delete");
    expect(fireEvent.keyDown(window, { key: "k", ctrlKey: true })).toBe(false);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("says when nothing matches and shows errors", async () => {
    show();
    fireEvent.keyDown(window, { key: "k", metaKey: true });
    const input = screen.getByRole("combobox");
    fireEvent.change(input, { target: { value: "zzz" } });
    await screen.findByText("No chats found.");
    vi.mocked(searchConversations).mockRejectedValueOnce(new Error("boom"));
    fireEvent.change(input, { target: { value: "fail" } });
    expect((await screen.findByRole("alert")).textContent).toContain("boom");
  });
});
