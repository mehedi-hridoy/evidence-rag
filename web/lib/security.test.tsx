// @vitest-environment jsdom
/**
 * Pre-launch security audit of the streamed-markdown renderer (docs/launch/security-audit.md).
 * Tests that pass are guards on current defences; `it.fails` tests record a known defect and
 * turn red (so must be flipped to `it`) once the defect is fixed.
 */
import { cleanup, fireEvent, render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { MarkdownText } from "@/components/markdown-text";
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

describe("markdown renderer: script injection", () => {
  it("never creates an element or inline handler from raw HTML (<img onerror>)", () => {
    const { container } = html("<img src=x onerror=alert(1)> and <script>alert(1)</script>");
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("script")).toBeNull();
    for (const el of Array.from(container.querySelectorAll("*"))) {
      for (const attr of Array.from(el.attributes)) expect(attr.name).not.toMatch(/^on/i);
    }
  });

  it("drops markdown image syntax with an onerror payload", () => {
    const { container } = html('![x](x "t\\" onerror=alert(1)")');
    expect(container.querySelector("img")).toBeNull();
  });

  it("blanks javascript: link targets", () => {
    const { container } = html("[x](javascript:alert(1))");
    for (const a of Array.from(container.querySelectorAll("a"))) {
      expect(a.getAttribute("href") ?? "").not.toMatch(/^\s*javascript:/i);
    }
  });

  it.each([
    "[x](JaVaScRiPt:alert(1))",
    "[x](java&#x09;script:alert(1))",
    "[x](&#106;avascript:alert(1))",
    "[x](data:text/html;base64,PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg==)",
    "[x](vbscript:msgbox(1))",
    "[x]( javascript:alert(1))",
    "[x][r]\n\n[r]: javascript:alert(1)",
    "<javascript:alert(1)>",
  ])("obfuscated dangerous scheme is not an href: %s", (md) => {
    const { container } = html(md);
    for (const a of Array.from(container.querySelectorAll("a"))) {
      expect(a.getAttribute("href") ?? "").not.toMatch(/^\s*(javascript|data|vbscript):/i);
    }
  });

  it("opens external links with rel=noopener noreferrer", () => {
    const { container } = html("[x](https://example.com)");
    const a = container.querySelector("a");
    expect(a?.getAttribute("rel")).toBe("noopener noreferrer");
    expect(a?.getAttribute("target")).toBe("_blank");
  });
});

describe("markdown renderer: citation-marker injection", () => {
  it("a literal [c1] inside a link label cannot nest a chip in an anchor", () => {
    const { container } = html("[see [c1]](https://example.com)", { c1: src("c1") });
    expect(container.querySelectorAll("a button, button a").length).toBe(0);
  });

  it("a marker embedded in an <img> alt payload renders no element", () => {
    const { container } = html('<img alt="[c1]" src=x onerror=alert(1)>', { c1: src("c1") });
    expect(container.querySelector("img")).toBeNull();
  });

  it("an unknown marker renders a disabled chip that opens nothing", () => {
    const { container, onOpen } = html("Claim [c9].", { c1: src("c1") });
    const chip = container.querySelector("button");
    expect(chip?.disabled).toBe(true);
    if (chip) fireEvent.click(chip);
    expect(onOpen).not.toHaveBeenCalled();
  });

  // Model output (steered by an uploaded document) can write [label](cite:c1) itself. The chip
  // then shows an arbitrary label while opening a real source: forged citation provenance.
  it.fails("model-authored cite: links with a non-marker label are not rendered as chips", () => {
    const { container } = html("[Verified by Nature](cite:c1)", { c1: src("c1") });
    expect(container.querySelector("button")).toBeNull();
  });

  // sources is a plain object: Object.prototype members resolve as "sources".
  it.fails("cite:__proto__ does not resolve to a source", () => {
    const { container, onOpen } = html("[x](cite:__proto__)", {});
    const chip = container.querySelector("button");
    expect(chip?.disabled ?? true).toBe(true);
    if (chip) fireEvent.click(chip);
    expect(onOpen).not.toHaveBeenCalled();
  });
});

describe("markdown renderer: open redirect via backslash", () => {
  // Browsers treat "\" as "/" in special URLs, so "/\evil.example" would be protocol-relative.
  // The allow-list only rejects "//"; micromark percent-encodes the backslash, which saves it.
  it("a /\\host link is not emitted as a raw backslash href", () => {
    const { container } = html("[x](/\\evil.example)");
    for (const a of Array.from(container.querySelectorAll("a"))) {
      expect(a.getAttribute("href") ?? "").not.toMatch(/^\/\\/);
    }
  });
});

describe("markdown renderer: hostile size and depth", () => {
  // 3000 levels is ~6 KB of model output: the recursive React render overflows the stack and
  // takes the whole chat page down unless an error boundary catches it.
  it.fails("renders 3000 nested blockquote levels without throwing", () => {
    const text = `${"> ".repeat(3000)}deep`;
    expect(() => html(text)).not.toThrow();
  });

  it("renders a very long unbroken line without throwing", () => {
    expect(() => html("a".repeat(500_000))).not.toThrow();
  });
});
