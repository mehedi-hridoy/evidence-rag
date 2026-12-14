import { describe, expect, it } from "vitest";
import { detectLang } from "./lang";

describe("detectLang", () => {
  it("tags Bangla text", () => {
    expect(detectLang("আমি তোমাকে ভালোবাসি।")).toBe("bn");
  });
  it("leaves English untagged", () => {
    expect(detectLang("Hello, how do I declare a path parameter?")).toBeUndefined();
  });
  it("tags Bangla with a citation marker and Latin term", () => {
    expect(detectLang("ফাস্টএপিআই (FastAPI) একটি ফ্রেমওয়ার্ক [1]")).toBe("bn");
  });
  it("leaves English with one Bangla word untagged", () => {
    expect(detectLang("The word বাংলা means Bengali in the docs")).toBeUndefined();
  });
  it("handles empty and letterless text", () => {
    expect(detectLang("")).toBeUndefined();
    expect(detectLang("123 [1] !?")).toBeUndefined();
  });
});
