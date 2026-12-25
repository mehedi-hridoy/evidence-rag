import { useCallback, useSyncExternalStore } from "react";

const CHANGE = "evidencerag:stored";

export const SIDEBAR_KEY = "evidencerag.sidebarCollapsed";
export const SIDEBAR_WIDTH_KEY = "evidencerag.sidebarWidth";
export const SOURCE_WIDTH_KEY = "evidencerag.sourceWidth";
export const COLLECTION_KEY = "evidencerag.lastCollection";

/** localStorage can be blocked (private mode, sandboxed frames): then this lasts until a reload. */
const fallback = new Map<string, string>();

export function readStored(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return fallback.get(key) ?? null;
  }
}

export function writeStored(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    fallback.set(key, value);
  }
  window.dispatchEvent(new Event(CHANGE));
}

function subscribe(onChange: () => void) {
  window.addEventListener(CHANGE, onChange);
  window.addEventListener("storage", onChange);
  return () => {
    window.removeEventListener(CHANGE, onChange);
    window.removeEventListener("storage", onChange);
  };
}

/** A remembered string; null on the server and until something was stored. */
export function useStored(key: string): [string | null, (value: string) => void] {
  const value = useSyncExternalStore(
    subscribe,
    () => readStored(key),
    () => null,
  );
  const set = useCallback((v: string) => writeStored(key, v), [key]);
  return [value, set];
}
