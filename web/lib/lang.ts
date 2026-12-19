/**
 * Script-based language tag for a message. The backend sends no language, so detect it here.
 * Mirrors backend `core/language.py::text_language`: Bengali LETTERS (not digits or vowel-sign
 * marks) at or above 30% of all letters is "bn". Letterless text and everything else stay
 * untagged, so the page's lang applies. Bangla is BMP: no surrogate pairs.
 */
const BENGALI_SHARE = 0.3;
const LETTER = /\p{L}/gu;
const BENGALI_LETTER = /(?=\p{L})[ঀ-৿]/gu;

export function detectLang(text: string): "bn" | undefined {
  const letters = text.match(LETTER)?.length ?? 0;
  if (letters === 0) return undefined;
  const bengali = text.match(BENGALI_LETTER)?.length ?? 0;
  return bengali / letters >= BENGALI_SHARE ? "bn" : undefined;
}
