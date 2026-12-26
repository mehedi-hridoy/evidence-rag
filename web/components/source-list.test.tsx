// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { Source } from "@/lib/chat-model";
import { SourceList } from "./source-list";

afterEach(cleanup);
const at = (marker: string, filename: string, location: string | null): Source => ({
  marker, filename, location, chunk_id: "k", document_id: "d", start_char: 0, end_char: 9,
});
const sources = {
  c1: at("c1", "book.pdf", "Viruses, page 5"),
  c2: at("c2", "book.pdf", "pages 7-8"),
  c3: at("c3", "other.pdf", "page 1"),
  c4: at("c4", "plain.txt", null),
};

it("lists the cited places by file, once each, and opens them", () => {
  const onOpen = vi.fn();
  render(<SourceList text="A [c2]. B [c1, c2]. C [c4]." sources={sources} onOpen={onOpen} />);
  expect(screen.getAllByRole("listitem").map((li) => li.textContent)).toEqual(["book.pdfc2: pages 7-8c1: Viruses, page 5"]);
  fireEvent.click(screen.getByRole("button", { name: "c1: Viruses, page 5" }));
  expect(onOpen).toHaveBeenCalledWith(sources.c1);
});

it("shows nothing without a known place", () => {
  const { container } = render(<SourceList text="C [c4]. D [c9]." sources={sources} onOpen={() => {}} />);
  expect(container.innerHTML).toBe("");
});
