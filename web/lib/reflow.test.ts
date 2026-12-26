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
  it("keeps the rows of a table apart, so that one row can be marked", () => {
    const table = `Savings account 500 taka every year 4.5 percent interest rate
Current account 900 taka every year no interest is paid at all
Student account 0 taka every year 3.5 percent interest rate`;
    expect(reflow(table)).toBe(table);
    const [span] = evidenceSpans(reflow(table), ["The student account costs 0 taka every year and pays 3.5 percent interest."]);
    expect(table.slice(span.start, span.end)).toBe("Student account 0 taka every year 3.5 percent interest rate");
  });
  it.each([
    "It starts by itself and does not need any help from the person who runs it.\nTrojans\nA Trojan's power lies in the trust of the people who open it.",
    "ভাড়াটিয়া প্রতি মাসের সাত তারিখের মধ্যে ভাড়া ব্যাংকের মাধ্যমে পরিশোধ করবেন।\nজামানত\nদুই মাসের ভাড়ার সমান টাকা জামানত হিসেবে আগে দিতে হবে।",
  ])("keeps a heading after a long last line", (text) => {
    expect(reflow(text)).toBe(text);
  });
  it("joins the lines of a Bangla paragraph", () => {
    const text = "ভাড়াটিয়া প্রতি মাসের সাত তারিখের মধ্যে ভাড়া ব্যাংকের\nমাধ্যমে পরিশোধ করবেন এবং রসিদ নিজের কাছে রাখবেন।";
    expect(reflow(text)).toBe(text.replace("\n", " "));
  });
});
