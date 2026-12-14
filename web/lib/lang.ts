/** Script-based language tag for a message. The backend sends no language, so detect it here. */

const BENGALI = /[ঀ-৿]/gu;
const LETTER = /\p{L}/gu;

/**
 * "bn" when at least a third of the letters are Bengali script, else undefined (the page's
 * lang applies). Mixed text such as English with one Bangla term stays untagged, so only
 * Bangla-dominant messages get the Bangla line-height. Bangla is BMP: no surrogate pairs.
 */
export function detectLang(text: string): "bn" | undefined {
  const letters = text.match(LETTER)?.length ?? 0;
  if (letters === 0) return undefined;
  const bengali = text.match(BENGALI)?.length ?? 0;
  return bengali * 3 >= letters ? "bn" : undefined;
}
