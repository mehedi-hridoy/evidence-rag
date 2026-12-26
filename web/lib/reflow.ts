/** A line this long, against the longest ones, was broken by the page's edge and not by the writer. */
const FULL = 0.6;
const ITEM = /^\s*(?:[-*•▪◦–]|\(?[\p{N}a-z]{1,3}[.)])\s/u;

/**
 * Text read from a PDF has a line break at every line of the page. Turns those inside a paragraph
 * into spaces. The length stays the same, so offsets into the text stay right.
 */
export function reflow(text: string): string {
  const lines = text.split("\n");
  const lengths = lines.map((l) => l.trim().length).filter(Boolean).sort((a, b) => a - b);
  const widest = lengths[Math.floor(lengths.length * 0.9)] ?? 0;
  return lines.reduce((out, line, i) => {
    if (i === 0) return line;
    const above = lines[i - 1].trim();
    const joined = above.length >= widest * FULL && line.trim() !== "" && !ITEM.test(line);
    return out + (joined ? " " : "\n") + line;
  }, "");
}
