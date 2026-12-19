import { describe, expect, it } from "vitest";
import { detectLang } from "./lang";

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
