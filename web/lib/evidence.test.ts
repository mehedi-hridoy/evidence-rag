import { describe, expect, it } from "vitest";
import { citingSentences, evidenceSpans } from "./evidence";

const DOC =
  "# Policy\n\n## Leave\nStaff receive 23 days of paid leave per year. Up to 6 unused days carry over.\n\n## Remote work\nStaff may work remotely up to 3 days per week.";
const cut = (claims: string[], doc = DOC) => evidenceSpans(doc, claims).map((s) => doc.slice(s.start, s.end));

describe("citingSentences", () => {
  it("returns only the sentences citing the marker, without markers", () => {
    const text = "A is 1 [c1]. B is 2. [c2], [c1]\nC is 3 [c10].\n- D is 4 [c2, c1]";
    expect(citingSentences(text, "c1")).toEqual(["A is 1 .", "B is 2. ,", "- D is 4"]);
    expect(citingSentences(text, "c10")).toEqual(["C is 3 ."]);
    expect(citingSentences(text, "c3")).toEqual([]);
  });
  it("splits Bangla sentences at the danda", () => {
    expect(citingSentences("প্রথম কথা [c1]। দ্বিতীয় কথা [c2]।", "c2")).toEqual(["দ্বিতীয় কথা ।"]);
  });
});

describe("evidenceSpans", () => {
  it("picks the closest sentence, never a heading", () => {
    expect(cut(["Staff get 23 days of paid leave per year."])).toEqual([
      "Staff receive 23 days of paid leave per year.",
    ]);
  });
  it("merges neighbours on one line and keeps distant ones apart", () => {
    const both = ["Staff receive 23 days of paid leave.", "Up to 6 unused days carry over."];
    expect(cut(both)).toEqual([
      "Staff receive 23 days of paid leave per year. Up to 6 unused days carry over.",
    ]);
    expect(cut([both[1], "Staff may work remotely up to 3 days."])).toHaveLength(2);
  });
  it("does not match on common words or a single shared word", () => {
    const doc = "The default is to raise an error when it is missing. Requests time out after five seconds.";
    expect(cut(["The default is 5 seconds."], doc)).toEqual([]);
  });
  it("does not end a sentence at an abbreviation", () => {
    expect(citingSentences("Use a validator, e.g. Query [c1].", "c1")).toEqual(["Use a validator, e.g. Query ."]);
  });
  it("matches Bangla in either Unicode form, with offsets into the original text", () => {
    const doc = "😀 অফিস সকালে খোলে। কর্মীরা বছরে ২৩ দিন ছুটি পায়।";
    const want = ["কর্মীরা বছরে ২৩ দিন ছুটি পায়।"];
    expect(cut(["কর্মীরা ২৩ দিন ছুটি পায়।".normalize("NFC")], doc.normalize("NFC"))).toEqual(want.map((w) => w.normalize("NFC")));
    expect(cut(["কর্মীরা ২৩ দিন ছুটি পায়।".normalize("NFC")], doc.normalize("NFD"))).toEqual(want.map((w) => w.normalize("NFD")));
  });
  it("finds nothing when any claim has no close sentence", () => {
    expect(cut(["কর্মীরা ২৩ দিন ছুটি পান।"])).toEqual([]);
    expect(cut(["Staff receive 23 days of paid leave.", "The canteen closes early on Friday."])).toEqual([]);
    expect(cut([])).toEqual([]);
    expect(cut(["x"], "")).toEqual([]);
  });
});
