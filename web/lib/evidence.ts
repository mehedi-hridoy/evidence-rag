/**
 * Which sentences of a cited passage to highlight. Display only: a word-overlap match between the
 * answer's sentences and the passage, not a verdict (the server's claim check gives those).
 */
export interface Span {
  start: number;
  end: number;
}

const MARKERS = /\[c\d+(?:\s*,\s*c\d+)*\]/g;
// A sentence with the citations after its final punctuation, or the rest of a line.
const SENTENCE = /[^\n]*?[.!?।]+["')”’]*(?:[ \t]*[,;]?[ \t]*\[c\d+(?:\s*,\s*c\d+)*\])*(?=\s|$)|[^\n]+/g;
const WORD = /[\p{L}\p{M}\p{N}]+/gu;
const HEADING = /^\s{0,3}#{1,6}(\s|$)/;
/** Share of the answer sentence's words the passage sentence must hold. */
const MIN_SHARE = 0.5;

const words = (s: string) => new Set(s.toLowerCase().match(WORD) ?? []);

/** Sentences of `text` that cite `marker` ("c1"), without their markers. */
export function citingSentences(text: string, marker: string): string[] {
  const cites = new RegExp(`\\b${marker}\\b`);
  return (text.match(SENTENCE) ?? [])
    .filter((s) => (s.match(MARKERS) ?? []).some((m) => cites.test(m)))
    .map((s) => s.replace(MARKERS, "").trim())
    .filter((s) => words(s).size > 0);
}

/**
 * The passage sentence closest to each claim, in order, neighbours merged. Empty when any claim has
 * no close match (another language, a paraphrase): the caller then highlights the whole passage
 * rather than pointing at part of the evidence.
 */
export function evidenceSpans(passage: string, claims: readonly string[]): Span[] {
  const units = [...passage.matchAll(SENTENCE)]
    .map((m) => {
      const lead = m[0].length - m[0].trimStart().length;
      return { start: m.index + lead, end: m.index + m[0].trimEnd().length, words: words(m[0]), text: m[0] };
    })
    .filter((u) => u.words.size > 0 && !HEADING.test(u.text));
  const picked = new Set<number>();
  for (const claim of claims) {
    const wanted = words(claim);
    let best = -1;
    let bestShared = 0;
    units.forEach((u, i) => {
      let shared = 0;
      for (const w of wanted) if (u.words.has(w)) shared += 1;
      if (shared > bestShared) [best, bestShared] = [i, shared];
    });
    if (best < 0 || bestShared < wanted.size * MIN_SHARE) return [];
    picked.add(best);
  }
  const out: Span[] = [];
  for (const i of [...picked].sort((a, b) => a - b)) {
    const { start, end } = units[i];
    const last = out.at(-1);
    if (last && passage.slice(last.end, start).trim() === "" && !passage.slice(last.end, start).includes("\n")) last.end = end;
    else out.push({ start, end });
  }
  return out;
}
