// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Collection } from "@/lib/api";
import { defaultCollection } from "./chat-route";
import { CollectionPicker } from "./collection-picker";

afterEach(cleanup);

const col = (id: string, name: string, indexed = true): Collection => ({
  id,
  name,
  created_at: "",
  document_count: 1,
  test_data: false,
  active_build_id: indexed ? "b" : null,
});

describe("defaultCollection", () => {
  const items = [col("1", "Empty", false), col("2", "Ready"), col("3", "Other")];
  it("takes the last one used, else the first with an index, else the first", () => {
    expect(defaultCollection(items, "3")).toBe("3");
    expect(defaultCollection(items, "deleted")).toBe("2");
    expect(defaultCollection([items[0]], null)).toBe("1");
    expect(defaultCollection([], "3")).toBeNull();
  });
});

describe("CollectionPicker", () => {
  const many = Array.from({ length: 9 }, (_, i) => col(`${i}`, `Set ${i}`, i !== 4));

  it("searches a long list, flags a missing index and reports the choice", () => {
    const onSelect = vi.fn();
    render(<CollectionPicker collections={many} selectedId="0" onSelect={onSelect} />);
    fireEvent.click(screen.getByRole("button", { name: "Collection: Set 0" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Search collections" }), {
      target: { value: "set 4" },
    });
    const option = screen.getByRole("button", { name: /Set 4/ });
    expect(option.textContent).toContain("no index");
    expect(screen.queryByRole("button", { name: /Set 3/ })).toBeNull();
    fireEvent.click(option);
    expect(onSelect).toHaveBeenCalledWith("4");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("has no search box for a short list and closes on Escape", () => {
    render(<CollectionPicker collections={many.slice(0, 2)} selectedId="0" onSelect={vi.fn()} />);
    const trigger = screen.getByRole("button", { name: "Collection: Set 0" });
    fireEvent.click(trigger);
    expect(screen.queryByRole("textbox")).toBeNull();
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });
});
