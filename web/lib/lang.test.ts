import { describe, expect, it } from "vitest";
import { detectLang, langAttr } from "./lang";

// Cases copied from backend tests/unit/core/test_language.py (PR #150); "en"/"other" -> undefined.
const CASES: [string, "bn" | undefined][] = [
  ["How do I reset my password?", undefined],
  ["Café résumé naïve", undefined],
  ["পাসওয়ার্ড কীভাবে রিসেট করব?", "bn"],
  ["", undefined],
  ["   \n", undefined],
  ["12345 6789", undefined],
  ["?!... --", undefined],
  ["पासवर्ड कैसे बदलें", undefined],
  ["пароль", undefined],
  ["আমি API key চাই", "bn"],
  ["Reset করুন password now please", undefined],
  ["ab কখ", "bn"],
  ["abcd কখ", "bn"],
  ["abcdefg কখ", undefined],
  ["2024 সালের রিপোর্ট", "bn"],
  ["ab कख", undefined],
  ["See page ১২৩ and ৪৫৬", undefined], // Bengali digits are not letters
];

describe("detectLang", () => {
  it.each(CASES)("%j -> %s", (text, want) => {
    expect(detectLang(text)).toBe(want);
  });
});

describe("langAttr", () => {
  it("prefers the server language, falls back to detection when absent", () => {
    expect(langAttr({ text: "plain english", language: "bn" })).toBe("bn");
    expect(langAttr({ text: "আমি তোমাকে ভালোবাসি।", language: "en" })).toBeUndefined();
    expect(langAttr({ text: "123", language: "other" })).toBeUndefined();
    expect(langAttr({ text: "আমি তোমাকে ভালোবাসি।" })).toBe("bn");
    expect(langAttr({ text: "plain english" })).toBeUndefined();
  });

  it("ignores a stored server language while streaming", () => {
    const bn = "আমি তোমাকে ভালোবাসি।";
    expect(langAttr({ text: bn, language: "en", status: "streaming" })).toBe("bn");
    expect(langAttr({ text: "plain", language: "bn", status: "streaming" })).toBeUndefined();
    expect(langAttr({ text: bn, language: "en", status: "completed" })).toBeUndefined();
  });
});
