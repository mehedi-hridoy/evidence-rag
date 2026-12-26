/**
 * Whether the composer may take focus on its own. It often becomes usable late (collections load,
 * files finish indexing), by when the reader may be in a dialog or a field: search, a chat rename.
 */
export function mayTakeFocus(): boolean {
  return !(
    document.querySelector('[aria-modal="true"]') || document.activeElement?.matches("input")
  );
}
