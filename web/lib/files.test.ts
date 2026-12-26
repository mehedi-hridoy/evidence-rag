import { describe, expect, it } from "vitest";
import { MAX_FILE_BYTES, checkFiles, collectionName } from "./files";

const file = (name: string, size = 3) => new File([new Uint8Array(size)], name, { lastModified: 1 });

describe("checkFiles", () => {
  it("accepts the three types, in any case and with Bangla names", () => {
    const files = [file("a.md"), file("B.TXT"), file("ছুটির নীতি.pdf"), file("at-limit.md", MAX_FILE_BYTES)];
    expect(checkFiles(files)).toEqual({ accepted: files, problems: [] });
  });

  it("says why each other file was left out", () => {
    const first = file("a.md");
    const { accepted, problems } = checkFiles(
      [file("photo.png"), file(".md"), file("empty.txt", 0), file("big.pdf", MAX_FILE_BYTES + 1), file("a.md")],
      [first],
    );
    expect(accepted).toEqual([]);
    expect(problems).toEqual([
      "photo.png: only .md, .txt and .pdf files can be added.",
      ".md: only .md, .txt and .pdf files can be added.",
      "empty.txt is empty.",
      "big.pdf is larger than 50 MB.",
      "a.md is already attached.",
    ]);
  });

  it("takes at most 200 files", () => {
    const many = Array.from({ length: 201 }, (_, i) => file(`${i}.md`));
    const { accepted, problems } = checkFiles(many);
    expect(accepted).toHaveLength(200);
    expect(problems).toEqual(["200.md: at most 200 files at a time."]);
  });
});

describe("collectionName", () => {
  it("drops the extension and avoids taken names, ignoring case", () => {
    expect(collectionName("Leave policy.v2.pdf", [])).toBe("Leave policy.v2");
    expect(collectionName("notes.md", ["Notes", "notes (2)"])).toBe("notes (3)");
    expect(collectionName("ছুটি.txt", [])).toBe("ছুটি");
    expect(collectionName("   .md", [])).toBe("Attached files");
  });

  it("drops direction overrides, as the server does for file names", () => {
    expect(collectionName("a\u202egpj\u200f.md", [])).toBe("agpj");
  });

  it("stays within the name limit", () => {
    expect(collectionName(`${"a".repeat(240)}.md`, [])).toHaveLength(190);
  });
});
