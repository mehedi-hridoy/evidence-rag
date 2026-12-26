import { describe, expect, it } from "vitest";
import { evidenceSpans } from "./evidence";
import { reflow } from "./reflow";

const PAGE = `roy your files or even wreck your computer or network. A
Trojan’s power lies in the fact that you gladly let them into your computer or
network thinking it’s a legit and harmless program, and the worse enemies
are those that come from within.
Worms
Self-contained but destructive malicious programs that have the power to
replicate or multiply itself.`;

describe("reflow", () => {
  it("joins the lines of a paragraph and keeps headings and the length", () => {
    const out = reflow(PAGE);
    expect(out).toHaveLength(PAGE.length);
    expect(out).toContain("A Trojan’s power lies in the fact that you gladly let them into your computer or network");
    expect(out).toContain("within.\nWorms\nSelf-contained");
  });
  it("keeps blank lines and list items", () => {
    const list = "These are the rules everyone in the house follows:\n- No smoking in any of the rooms of the house\n- Quiet after ten in the evening, every day\n\nEnd";
    expect(reflow(list)).toBe(list);
  });
  it("lets the closest sentence be found across lines", () => {
    const claim = "A Trojan's power relies on the fact that users willingly let them into their computer or network thinking they are legitimate and harmless.";
    const text = reflow(PAGE);
    const [span, ...rest] = evidenceSpans(text, [claim]);
    expect(rest).toEqual([]);
    expect(text.slice(span.start, span.end)).toMatch(/^A Trojan’s power .* come from within\.$/);
  });
});
