import { visitorHeaders } from "./visitor";

/** Launch access key (ADR-0037): build-time env, else the one the user entered (localStorage). */
const STORAGE_KEY = "evidencerag.accessKey";
export const UNAUTHORIZED_EVENT = "evidencerag:unauthorized";

export function getAccessKey(): string | null {
  const fromEnv = process.env.NEXT_PUBLIC_ACCESS_KEY;
  if (fromEnv) return fromEnv;
  if (typeof window === "undefined") return null;
  try {
    return window.localStorage.getItem(STORAGE_KEY) || null;
  } catch {
    return null;
  }
}

export function setAccessKey(key: string): void {
  window.localStorage.setItem(STORAGE_KEY, key.trim());
}

/** The headers that say who is calling. Every request to the API takes them from here. */
export function authHeaders(): Record<string, string> {
  const key = getAccessKey();
  return { ...(key ? { Authorization: `Bearer ${key}` } : {}), ...visitorHeaders() };
}

/** Merge those headers into `init`; a no-op when there are none. */
export function withAuth(init?: RequestInit): RequestInit | undefined {
  const headers = authHeaders();
  if (Object.keys(headers).length === 0) return init;
  return { ...init, headers: { ...(init?.headers as Record<string, string>), ...headers } };
}

/** Tell the UI a request was rejected so it can ask for the key. */
export function notifyUnauthorized(code?: string): void {
  // A missing visitor secret is not solved by an access key.
  if (code === "visitor_required") return;
  if (typeof window !== "undefined")
    window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
}
