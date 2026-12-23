// @vitest-environment jsdom
/**
 * Pre-launch security audit of the streamed-markdown renderer (docs/launch/security-audit.md).
 * Regression tests for the findings fixed from that audit.
 */
import { cleanup, fireEvent, render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { MarkdownText } from "./markdown-text";
import type { Source } from "@/lib/chat-model";

afterEach(cleanup);

const src = (marker: string): Source => ({
  marker,
  chunk_id: "k",
  document_id: "d",
  filename: "f.md",
  start_char: 0,
  end_char: 1,
});

function html(text: string, sources: Record<string, Source> = {}, onOpen = vi.fn()) {
  const view = render(
    <MarkdownText text={text} sources={sources} activeMarker={null} onOpenSource={onOpen} />,
  );
  return { ...view, onOpen };
}

describe("forged citations and hostile depth", () => {
  it("model-authored cite: links with a non-marker label are not rendered as chips", () => {
    const { container } = html("[Verified by Nature](cite:c1)", { c1: src("c1") });
    expect(container.querySelector("button")).toBeNull();
    expect(container.textContent).toContain("Verified by Nature");
  });

  it("reference-style cite: links are not chips either", () => {
    const { container } = html("[x][r]\n\n[r]: cite:c1", { c1: src("c1") });
    expect(container.querySelector("button")).toBeNull();
  });

  it("app-generated [c1] markers still become chips", () => {
    const { container, onOpen } = html("Claim [c1].", { c1: src("c1") });
    const chip = container.querySelector("button");
    expect(chip?.textContent).toBe("c1");
    if (chip) fireEvent.click(chip);
    expect(onOpen).toHaveBeenCalledTimes(1);
  });

  it("cite:__proto__ does not resolve to a source", () => {
    const { container, onOpen } = html("[x](cite:__proto__)", {});
    const chip = container.querySelector("button");
    expect(chip?.disabled ?? true).toBe(true);
    if (chip) fireEvent.click(chip);
    expect(onOpen).not.toHaveBeenCalled();
  });

  it("renders 3000 nested blockquote levels without throwing", () => {
    const text = `${"> ".repeat(3000)}deep`;
    expect(() => html(text)).not.toThrow();
  });

  it("falls back to plain text when rendering throws", () => {
    const spy = vi.spyOn(console, "error").mockImplementation(() => {});
    const sources = new Proxy({}, {
      getOwnPropertyDescriptor: () => {
        throw new Error("boom");
      },
    }) as Record<string, Source>;
    const { container } = html("Claim [c1] here", sources);
    expect(container.textContent).toBe("Claim [c1] here");
    spy.mockRestore();
  });
});
