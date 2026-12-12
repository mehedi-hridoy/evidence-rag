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

/** Merge the Bearer header into `init`; a no-op when no key is configured. */
export function withAuth(init?: RequestInit): RequestInit | undefined {
  const key = getAccessKey();
  if (!key) return init;
  return {
    ...init,
    headers: {
      ...(init?.headers as Record<string, string>),
      Authorization: `Bearer ${key}`,
    },
  };
}

/** EventSource cannot send headers, so the events URL carries the key as a query parameter. */
export function withAccessKeyParam(url: string): string {
  const key = getAccessKey();
  if (!key) return url;
  return `${url}${url.includes("?") ? "&" : "?"}access_key=${encodeURIComponent(key)}`;
}

/** Tell the UI a request was rejected so it can ask for the key. */
export function notifyUnauthorized(): void {
  if (typeof window !== "undefined")
    window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
}
