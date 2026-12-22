/**
 * Fallback only: the messages API sends each message's `language` (backend text_language), which
 * `langAttr` prefers. This client-side detection covers text still streaming in.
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

/**
 * The `lang` attribute for a message: the server's language once the message is no longer
 * streaming (a stored value describes the previous text on replay/regenerate), else detection.
 * "en" and "other" stay untagged (the page is already en); only "bn" needs a tag for the font.
 */
export function langAttr(m: {
  text: string;
  language?: "en" | "bn" | "other";
  status?: string;
}): "bn" | undefined {
  if (m.language !== undefined && m.status !== "streaming") return m.language === "bn" ? "bn" : undefined;
  return detectLang(m.text);
}
